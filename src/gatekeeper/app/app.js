// The app's frame (docs/app-screens.md): the side bar, the top bar, the routes, the polling, and
// window.App, which every screen-*.js registers with. A classic script, no outside library. Every
// word is a fixed word of the design or a value read from the page server; where the data lacks a
// value, the slot is left out. Each screen's own drawing lives in its screen-*.js file.
(function () {
  'use strict';

  var LATE_AFTER_S = 30;   // a helper not heard this many seconds after signing is late
  var CHANGES_EVERY_MS = 1000;
  var SLOW_EVERY_MS = 2000;
  var CLOCK_TICK_MS = 1000;      // the screen is drawn again this often, so the helpers' seconds keep time with the top bar
  var TITLE_CUT_CHARS = 28;      // cutShort cuts a title to about this many characters

  // ---- small helpers (shared with the screens as App.util) ----
  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function ico(path) {
    return '<svg class="ico" width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" ' +
      'stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round">' + path + '</svg>';
  }
  var ICON = {
    chevron: '<path d="M4.5 5.5L7 8l2.5-2.5"/>',
    search: '<circle cx="6.2" cy="6.2" r="3.4"/><path d="M8.8 8.8l2.8 2.8"/>',
    pencil: '<path d="M9.2 2.8l2 2L5 11H3v-2z"/>',
    product: '<path d="M2.5 6.5 7 2.5l4.5 4v5h-9z"/><path d="M5.6 11.5V8.6h2.8v2.9"/>',
    notes: '<rect x="2.5" y="3" width="9" height="8" rx="1.5"/><path d="M8.5 3v8"/>',
    talk: '<path d="M2.5 3.5h9v6h-5l-2.5 2v-2h-1.5z"/>',
    helpers: '<rect x="2.5" y="4.5" width="9" height="7" rx="2"/><path d="M7 4.5V2.5"/>' +
      '<circle cx="5.3" cy="8" r=".7" fill="currentColor" stroke="none"/>' +
      '<circle cx="8.7" cy="8" r=".7" fill="currentColor" stroke="none"/>',
    graph: '<circle cx="3.2" cy="7" r="1.5"/><circle cx="10.8" cy="3.4" r="1.5"/><circle cx="10.8" cy="10.6" r="1.5"/>' +
      '<path d="M4.6 6.3l4.8-2.3M4.6 7.7l4.8 2.3"/>',
    braces: '<path d="M5 2.5c-1.2 0-1.6.6-1.6 1.6v1.3c0 .8-.4 1.3-1.2 1.6.8.3 1.2.8 1.2 1.6v1.3c0 1 .4 1.6 1.6 1.6M9 2.5c1.2 0 1.6.6 1.6 1.6v1.3c0 .8.4 1.3 1.2 1.6-.8.3-1.2.8-1.2 1.6v1.3c0 1-.4 1.6-1.6 1.6"/>',
    plus: '<path d="M7 3v8M3 7h8"/>',
    laptop: '<path d="M2.5 4h9M4.2 7h5.6M5.8 10h2.4"/>',
    demo: '<rect x="2.5" y="3" width="9" height="8" rx="1.5"/><path d="M6 5.6v2.8l2.4-1.4z"/>',
    research: '<path d="M3 3.5h8M3 7h8M3 10.5h5"/><circle cx="10.5" cy="10.5" r="1.6"/>',
    rights: '<path d="M7 2.5v9M3.5 11.5h7M3 4.5h8M4.2 4.5L2.8 8h2.8L4.2 4.5zM9.8 4.5L8.4 8h2.8L9.8 4.5z"/>',
    work: '<path d="M3 3.5h8M3 7h8M3 10.5h8"/><path d="M1.6 3.5h.1M1.6 7h.1M1.6 10.5h.1"/>',
    agents: '<rect x="2.5" y="2.5" width="9" height="9" rx="2"/><path d="M5 7.2l1.5 1.5L9.2 5.6"/>',
    gear: '<path d="M6.4 3.0L6.4 1.2L7.6 1.2L7.6 3.0L9.4 3.7L10.7 2.5L11.5 3.3L10.3 4.6L11.0 6.4L12.8 6.4L12.8 7.6L11.0 7.6L10.3 9.4L11.5 10.7L10.7 11.5L9.4 10.3L7.6 11.0L7.6 12.8L6.4 12.8L6.4 11.0L4.6 10.3L3.3 11.5L2.5 10.7L3.7 9.4L3.0 7.6L1.2 7.6L1.2 6.4L3.0 6.4L3.7 4.6L2.5 3.3L3.3 2.5L4.6 3.7Z"/><circle cx="7" cy="7" r="1.8"/>',
    pins: '<path d="M7 12V8"/><circle cx="7" cy="5.2" r="2.7"/>',
    event: '<path d="M4 12V2.5"/><path d="M4 3h6.2l-1.4 2.3 1.4 2.3H4"/>',
    copy: '<rect x="5" y="5" width="6.5" height="6.5" rx="1.2"/>' +
      '<path d="M9 5V3.7a1.2 1.2 0 0 0-1.2-1.2H3.7a1.2 1.2 0 0 0-1.2 1.2v4.1A1.2 1.2 0 0 0 3.7 9H5"/>'
  };
  function setHtml(el, html) {
    if (el._html !== html) { el._html = html; el.innerHTML = html; }
  }
  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function clockTime(iso) {   // HH:MM in the browser's own time zone
    var t = ms(iso);
    if (t == null) return '';
    var d = new Date(t);
    return pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function dur(seconds) {     // under a minute in seconds, then whole minutes, from 60 minutes hours and minutes
    var s = Math.max(0, Math.round(seconds));
    if (s < 60) return s + ' s';
    var m = Math.floor(s / 60);
    if (m < 60) return m + ' min';
    var h = Math.floor(m / 60);
    return h > 99 ? '>99 h' : h + ' h ' + (m % 60) + ' min';   // the longest text: "99 h 59 min"
  }
  var BRAND_MARK = '/app/brand/all-nighter-mark.svg';   // the real mark; the page server serves it (pageserver.py BRAND_MARK)
  function first(text) { return text ? String(text).trim().charAt(0).toUpperCase() : ''; }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
  function cutShort(text) {   // "You paste earlier copies…"
    text = String(text || '').trim();
    if (text.length <= TITLE_CUT_CHARS) return text;
    var cut = text.slice(0, TITLE_CUT_CHARS), at = cut.lastIndexOf(' ');
    if (at > 0) cut = cut.slice(0, at);
    return cut.replace(/[\s,;:.\-]+$/, '') + '…';
  }
  // A name written all in lower case is shown with a capital first letter (the rule hooks.py uses);
  // any other name as stored.
  function personName(name) {
    if (name == null || name === '') return '';
    name = String(name);
    return name === name.toLowerCase() && name !== name.toUpperCase() ? name.charAt(0).toUpperCase() + name.slice(1) : name;
  }
  var PROGRAMS = { 'claude-code': 'Claude Code', 'codex': 'Codex', 'opencode': 'OpenCode' };
  function programName(tool) {
    if (tool == null || tool === '') return '';
    return Object.prototype.hasOwnProperty.call(PROGRAMS, tool) ? PROGRAMS[tool] : String(tool);
  }
  function avatar(letter) { return '<span class="av">' + esc(letter) + '</span>'; }
  function pill(kind, text) {   // the design's .pill: kinds stop, warned, go, attn
    if (kind === 'attn') return '<span class="pill attn"><span class="dot hollow attn"></span>' + esc(text) + '</span>';
    return '<span class="pill"><span class="dot ' + esc(kind) + '"></span>' + esc(text) + '</span>';
  }
  // A version's place in its idea's line of versions: 1 for a first version, counted along `replaces`;
  // null when the version is not in the list.
  function versionNumber(versions, id) {
    var byId = {};
    (versions || []).forEach(function (v) { byId[v.id] = v; });
    if (!id || !byId[id]) return null;
    var n = 1, at = id, seen = {};
    for (;;) {
      seen[at] = 1;
      var next = ((byId[at] && byId[at].replaces) || []).filter(function (r) { return byId[r] && !seen[r]; })[0];
      if (!next) break;
      n++; at = next;
    }
    return n;
  }
  function topRight() {   // the right side of the top bar: nothing; a change is made in Talk (key C, onKeyC)
    return '';
  }
  // A real button that copies `text`; one click handler on the page does the copying (copyPress) and shows "Copied" for 2 s
  function copyButtonHtml(text, label) {
    return '<button type="button" class="btn sm" data-copy="' + esc(text) + '">' + ico(ICON.copy) +
      '<span class="cp-l" data-label="' + esc(label) + '">' + esc(label) + '</span></button>';
  }
  // A fold or button pressed with the pointer shows no focus ring; the keyboard still does (screen-*.css, html[data-ptr]).
  function pointerMode(on) {
    var r = typeof document !== 'undefined' ? document.documentElement : null;
    if (!r || !r.setAttribute) return;
    if (on) r.setAttribute('data-ptr', '1'); else r.removeAttribute('data-ptr');
  }
  function onPointer() { pointerMode(true); }
  function onAnyKey(e) { if (e && e.key && !/^(Shift|Control|Alt|Meta)$/.test(e.key)) pointerMode(false); }
  function copyText(text) {   // a promise of true when the text was copied
    function fallback() {
      try {
        var ta = document.createElement('textarea');
        ta.value = text; ta.setAttribute('readonly', '');
        ta.style.position = 'fixed'; ta.style.top = '0'; ta.style.left = '-9999px'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        var ok = document.execCommand('copy');
        document.body.removeChild(ta);
        return !!ok;
      } catch (_) { return false; }
    }
    if (typeof navigator !== 'undefined' && navigator.clipboard && navigator.clipboard.writeText) {
      return Promise.resolve().then(function () { return navigator.clipboard.writeText(text); })
        .then(function () { return true; }, function () { return fallback(); });
    }
    return Promise.resolve(fallback());
  }
  var COPIED_SHOWN_MS = 2000;    // a copy button's "Copied" label shows this long
  function copyPress(e) {   // true when the press was a copy button
    var b = e.target && e.target.closest ? e.target.closest('[data-copy]') : null;
    if (!b) return false;
    var l = b.querySelector('.cp-l');
    copyText(b.getAttribute('data-copy')).then(function (ok) {
      if (!ok || !l) return;
      l.textContent = 'Copied';
      if (b._cpTimer) clearTimeout(b._cpTimer);
      b._cpTimer = setTimeout(function () { l.textContent = l.getAttribute('data-label'); b._cpTimer = null; }, COPIED_SHOWN_MS);
    });
    return true;
  }
  function typingTarget(t) {
    if (!t) return false;
    var tag = String(t.tagName || '').toUpperCase();
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!t.isContentEditable ||
      (t.getAttribute && /^(|true|plaintext-only)$/.test(t.getAttribute('contenteditable') == null ? 'no' : t.getAttribute('contenteditable')));
  }
  function newChangeShown() {   // false on the judges' page (it has its own control bar): its key does nothing there
    return !(document.querySelector && document.querySelector('#rp-bar'));
  }
  function onKeyC(e) {   // "c" with no modifier opens a change in Talk (New change while Talk is off), unless a field has the focus or a change is open
    if (e.key !== 'c' && e.key !== 'C') return;
    if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.defaultPrevented) return;
    if (typingTarget(e.target)) return;
    if (/^#\/(new|talk\/change)(\/|$)/.test(location.hash)) return;
    if (!newChangeShown()) return;
    e.preventDefault();
    go(changeHref(''));
  }
  // The address a change is made at: Talk's change block with `talk` on and the Talk screen loaded, the New change screen otherwise.
  function changeHref(rest) { return (screens.talk && switchOn('talk') ? '#/talk/change' : '#/new') + (rest || ''); }
  function changeIn() { return screens.talk && switchOn('talk') ? 'Talk' : 'New change'; }   // the name of the place changeHref goes to
  function newRoute(hash) {   // the address an old New change link goes to while Talk is on (and its screen is loaded); null when the hash is not one
    var m = /^#\/new((?:\/.*)?)$/.exec(hash || '');
    return m && screens.talk && switchOn('talk') ? '#/talk/change' + m[1] : null;
  }

  // ---- state: the last good answer of each address ----
  var state = {
    changes: null,
    graph: null,
    helpers: null,
    copies: null, copiesAt: 0,   // performance.now() when the copies answer arrived
    switches: {}                 // GET /api/switches: a screen's name -> true when it is switched on; {} (all off) until it answers
  };

  // A screen the person has not looked at yet stays out of the side bar until its switch is on (docs/app-screens.md).
  function switchOn(name) { return state.switches[name] === true; }
  // A flag's words (GET /api/research, GET /api/changes/<id>): `at`, the UTC time they refer to, shown as the
  // person's own time of day before the closing full stop; any other UTC time inside the words is shown the same way.
  function flagWords(f) {
    var w = String((f && f.words) || '');
    w = w.replace(/\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z/g, function (m) { return clockTime(m) || m; });
    var when = f && f.at ? clockTime(f.at) : '';
    if (!when) return w;
    return /\.$/.test(w) ? w.slice(0, -1) + ' at ' + when + '.' : w + ' at ' + when;
  }

  function versionList() { return (state.changes && state.changes.changes) || []; }

  function drawnVersion() {      // the newest version with current: true (changes come newest first)
    var list = versionList();
    for (var i = 0; i < list.length; i++) if (list[i].current) return list[i];
    return null;
  }
  function personOnThisLaptop() { return state.copies && state.copies.person ? state.copies.person : null; }
  // stand-in words (picks page): shown on a judge's own copy that has no person, where nothing can be confirmed or pinned
  var NO_CONFIRM = 'To confirm changes, sign in with GitHub first (File menu). Then choose Start a project (File menu), press Try the example again and pick a new folder name.';
  function noConfirmLine() { var c = state.copies; return c && c.owned === true && !c.person ? NO_CONFIRM : ''; }   // '' on every other copy
  function thisLaptop() {        // a played session's copy is a viewer: the laptop it replays is this laptop
    var c = state.copies;
    return c ? (c.laptop || c.replay_of || c.copy || null) : null;   // a judge's copy names its own laptop (`laptop`)
  }
  function helperList() { return (state.helpers && state.helpers.helpers) || []; }
  function ownerOf(h) { return h && h.person ? h.person : null; }
  function isMine(h) {           // "yours": the helper's person is the person signing here, else its laptop is this laptop
    if (!h) return false;
    if (h.person) return !!personOnThisLaptop() && h.person === personOnThisLaptop();
    return !!thisLaptop() && h.laptop === thisLaptop();
  }
  function helperLetter(h) { return first(h && (h.person || h.name)); }

  // The session clock (ms): the largest of each other copy's newest record time plus the time since
  // that copy was last read (in the server's clock) and, when this copy has records of its own, the
  // server's clock; plus the time since the copies answer arrived.
  function sessionNow() {
    var c = state.copies;
    if (!c) return null;
    var served = ms(c.served_at);
    if (served == null) return null;
    var best = null;
    (c.others || []).forEach(function (o) {
      var rec = ms(o.newest_record_at), got = ms(o.last_received_at);
      if (rec == null || got == null) return;
      var t = rec + (served - got);
      if (best == null || t > best) best = t;
    });
    if ((c.own_records || 0) > 0 && (best == null || served > best)) best = served;
    if (best == null) best = served;
    return best + (performance.now() - state.copiesAt);
  }

  // ---- what the data says about each helper on the drawn version ----
  var KIND_OF = { 'stop': 'stop', 'warning': 'warned', 'carry on': 'go' };
  var WORD_OF = { stop: 'Stopped', warned: 'Warned', go: 'Carried on' };
  var LINE_OF = { stop: 'Heard it, stopped after ', warned: 'Heard it, warned after ', go: 'Heard it, carried on after ' };
  var BARE_OF = { stop: 'Heard it, stopped', warned: 'Heard it, warned', go: 'Heard it, carried on' };   // no time known

  // The programs the kit has hooks for (pinned to `hooks.PROGRAMS` by a test).
  var HOOKED_PROGRAMS = ['claude-code', 'codex', 'opencode'];
  // A helper cannot hear when a person listed it (`listed`) or when its program is not in the list (no hooks);
  // an Agent with no program keeps the usual waiting.
  function noHooks(tool, listed) { return !!listed || (tool != null && tool !== '' && HOOKED_PROGRAMS.indexOf(tool) < 0); }
  function appName() { return displayName() || 'This app'; }
  // a listed helper whose program has hooks cannot hear because it is listed, not because of its program
  function listedOnly(tool, listed) { return !!listed && !(tool != null && tool !== '' && HOOKED_PROGRAMS.indexOf(tool) < 0); }
  function noHooksLine(tool, listed) {
    if (listedOnly(tool, listed)) return 'It is listed, so ' + appName() + ' cannot tell it about changes.';
    return appName() + ' has no hooks for ' + programName(tool) + ', so it cannot hear.';
  }
  function noHooksLead(tools, listed) {   // "1 cannot hear: All-Nighter has no hooks for OpenCode." for the programs of the helpers with no hooks; `listed` (optional) is a list of flags, one for each tool
    if (!tools.length) return '';
    var seen = [], onlyListed = 0;
    tools.forEach(function (t, i) {
      if (listedOnly(t, listed && listed[i])) { onlyListed++; return; }
      var n = programName(t); if (seen.indexOf(n) < 0) seen.push(n);
    });
    var parts = [];
    if (seen.length) parts.push(appName() + ' has no hooks for ' + (seen.length === 1 ? seen[0] : seen.slice(0, -1).join(', ') + ' or ' + seen[seen.length - 1]));
    if (onlyListed) parts.push((seen.length ? 'it' : appName()) + ' cannot tell ' + (onlyListed === 1 ? '1 listed helper' : onlyListed + ' listed helpers') + ' about changes');
    return tools.length + ' cannot hear: ' + parts.join(', and ') + '.';
  }
  function notHeardWords(rows) {   // "1 has not heard yet." for the helpers that wait (not those that cannot hear); '' when none
    var n = rows.filter(function (r) { return r.kind === 'soon' || r.kind === 'late'; }).length;
    return n ? n + (n === 1 ? ' has' : ' have') + ' not heard yet.' : '';
  }
  // a listing a person ended is out of the counts of the changes signed after the ending (`ended.out_of` lists the current versions that are)
  // a finished sub-helper is out of the counts of a change it has not heard (`finished.out_of`), the same way
  function finishedFor(h, ver) { return !!(h && h.finished && ver && h.finished.out_of && h.finished.out_of.indexOf(ver.id) >= 0); }
  function endedFor(h, ver) { return finishedFor(h, ver) || !!(h && h.ended && ver && h.ended.out_of && h.ended.out_of.indexOf(ver.id) >= 0); }
  function endedPill(h) { return '<span class="pill soon"><span class="dot hollow"></span>' + (h && !h.ended && h.finished ? 'Finished' : 'Listing ended') + '</span>'; }   // stand-in words (picks page)
  function noHooksPill() { return '<span class="pill soon"><span class="dot hollow"></span>Cannot hear</span>'; }

  function toolOf(id) {
    var list = helperList();
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i].tool;
    return null;
  }
  function listedOf(id) {
    var list = helperList();
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i].listed_by || null;
    return null;
  }
  function cannotHearId(id) {
    var list = helperList();
    for (var i = 0; i < list.length; i++) if (list[i].id === id) return noHooks(list[i].tool, list[i].listed_by);
    return false;
  }

  // stand-in words (picks page): the Graph's helper second line shows an hour or more as whole hours, rounded down,
  // so its label never needs more than "59 min"'s room; the Helpers screen keeps dur's hours and minutes
  function durHours(seconds) {
    var s = Math.max(0, Math.round(seconds));
    if (s < 3600) return dur(s);
    var h = Math.floor(s / 3600);
    return h > 99 ? '>99 h' : h + ' h';
  }

  function worked(ver, graph, now) {
    var verAt = ms(ver.at);
    var elapsed = (now != null && verAt != null) ? Math.max(0, (now - verAt) / 1000) : null;
    var views = {}, rows = [];
    (graph.paths || []).forEach(function (p) {
      var kind, line, gline, wait = null;
      var heardAt = ms(p.heard_at);
      if (p.lit && KIND_OF[p.answer]) {
        kind = KIND_OF[p.answer];
        var after = (heardAt != null && verAt != null) ? Math.max(0, (heardAt - verAt) / 1000) : null;
        line = after == null ? BARE_OF[kind] : LINE_OF[kind] + dur(after);
        gline = after == null ? line : LINE_OF[kind] + durHours(after);
        wait = after;
      } else if (cannotHearId(p.helper)) {
        kind = 'nohooks'; line = 'Not heard yet'; wait = elapsed;   // waiting will not help: never late
      } else if (elapsed != null && elapsed >= LATE_AFTER_S) {
        kind = 'late'; line = 'Not heard for ' + dur(elapsed); gline = 'Not heard for ' + durHours(elapsed); wait = elapsed;
      } else {
        kind = 'soon'; line = 'Not heard yet'; wait = elapsed;
      }
      views[p.helper] = kind === 'nohooks' ? { kind: 'soon', line: 'Cannot hear' } : { kind: kind, line: gline == null ? line : gline };   // the Graph draws it as one that has not heard
      rows.push({ helper: p.helper, path: p, kind: kind, wait: wait, line: line, tool: toolOf(p.helper), listed_by: listedOf(p.helper) });
    });
    return { views: views, rows: rows, elapsed: elapsed, lateAfterS: LATE_AFTER_S };
  }

  // ---- screens and routes ----
  var screens = {};
  var current = { name: null, watches: [] };
  var cameFrom = null;   // the screen shown before the current one (the review of a part names the screen it was opened from)
  var ROUTE_NAMES = { product: 1, change: 1, helpers: 1, 'new': 1, notes: 1, graph: 1, demo: 1, event: 1, agents: 1, review: 1, rights: 1, work: 1, research: 1, talk: 1, question: 1, video: 1, pins: 1, settings: 1, comments: 1, compare: 1, design: 1, 'first-plan': 1 };

  function screen(name, def) { screens[name] = def || {}; }
  function screenDef(name) {   // the registered definition, so a screen's plain functions can hang on it and tests reach them
    return Object.prototype.hasOwnProperty.call(screens, name) ? screens[name] : null;
  }

  function defaultRoute() {
    return screens.product && screens.product.built ? 'product' : 'graph';
  }

  // What the Design row and #/design open while the switch tabs_seven is on: the Design screen when it is built and its
  // switches (pins, pins_options) are on, otherwise the Pins screen.
  function designScreen() { return screens.design && switchOn('pins') && switchOn('pins_options') ? 'design' : 'pins'; }
  // The route from the hash: { name, params }. An empty or unknown hash opens Product when it is
  // built, otherwise Graph.
  // With the switch `tabs_seven` on, seven side bar rows stand for more screens: an address that no longer has a row opens the
  // screen that took its place (`section` says where on it). null when the address is not one of those.
  function sevenRoute(name, params) {
    if (name === 'design') { var d = designScreen(); return { name: d, params: params, section: null, needs: d === 'design' ? 'pins_options' : 'pins' }; }   // Design is its own screen when it can open, else the Pins screen
    if (name === 'comments') return { name: 'pins', params: params, section: null, needs: 'pins' };   // Comments stay on Pins
    if (name === 'demo') return { name: 'event', params: [], section: 'demo' };
    if (name === 'notes') return { name: 'product', params: [], section: null };
    if (name === 'rights') return { name: 'settings', params: [], section: 'rights' };
    if (name === 'settings') return { name: 'settings', params: [], section: null };
    if (name === 'work') return { name: 'helpers', params: [], section: null };
    if (name === 'agents' && params.length < 2) return { name: 'helpers', params: [], section: null };   // a run's own addresses keep theirs
    return null;
  }

  function resolveRoute() {
    var h = location.hash || '';
    var m = /^#\/([^\/?]+)((?:\/[^\/]*)*)$/.exec(h);
    var seven = switchOn('tabs_seven');
    if (m && seven && Object.prototype.hasOwnProperty.call(ROUTE_NAMES, m[1])) {
      try {
        var rest7 = m[2].replace(/^\//, '').replace(/\/$/, '');
        var to = sevenRoute(m[1], rest7 === '' ? [] : rest7.split('/').map(decodeURIComponent));
        if (to) {
          if (screens[to.name] && (!to.needs || switchOn(to.needs))) return { name: to.name, params: to.params, section: to.section };
          return { name: defaultRoute(), params: [], section: null };
        }
      } catch (e7) { /* a malformed hash is an unknown one */ }
    }
    if (m && Object.prototype.hasOwnProperty.call(ROUTE_NAMES, m[1]) && screens[m[1]] &&
        ((m[1] !== 'settings' && m[1] !== 'comments') || seven) &&   // Settings' and Comments' addresses are unknown while tabs_seven is off
        (m[1] !== 'talk' || switchOn('talk')) &&   // Talk's address is unknown while its switch is off
        (m[1] !== 'agents' || switchOn('overnight')) &&   // so is Agents' while the All-Nighter's switch is off
        (m[1] !== 'review' || switchOn('overnight')) &&   // and the review of a part's
        (m[1] !== 'rights' || switchOn('team_calls')) &&   // and Rights' while the team calls switch is off
        (m[1] !== 'pins' || switchOn('pins')) &&   // and Pins' while the pins switch is off
        (m[1] !== 'compare' || (switchOn('pins') && switchOn('pins_options'))) &&   // and the compare screen's unless the options switch is on too
        (m[1] !== 'design' || (switchOn('pins') && switchOn('pins_options'))) &&   // and the Design screen's
        (m[1] !== 'work' || switchOn('work_list')) &&   // and the work list's while its switch is off
        !(screens[m[1]].unknownWhenOff && !screens[m[1]].built)) {   // a screen that is switched off has no address
      try {
        var rest = m[2].replace(/^\//, '').replace(/\/$/, '');   // "#/helpers/" has no params
        var params = rest === '' ? [] : rest.split('/').map(decodeURIComponent);
        if (m[1] === 'agents' && params.length < 2 && switchOn('orchestrator_decides')) return { name: 'helpers', params: [], section: null };   // All-Nighter decides: no Agents screen, AI helpers shows the run; #/agents/<run> alone has no screen either
        if (m[1] === 'work' && switchOn('orchestrator_decides')) return { name: 'helpers', params: [], section: null };   // All-Nighter decides: no Work list screen, AI helpers opens instead
        return { name: m[1], params: params, section: null };
      } catch (e) { /* a malformed hash is an unknown one */ }
    }
    return { name: defaultRoute(), params: [], section: null };
  }

  function makeCtx(r) {
    var ver = drawnVersion();
    var graph = ver && state.graph && state.graph.version === ver.id ? state.graph : null;
    var now = sessionNow();
    var work = ver && graph ? worked(ver, graph, now) : null;
    var late = work ? work.rows.filter(function (x) { return x.kind === 'late'; }) : [];
    var longest = late.reduce(function (m, x) { return Math.max(m, x.wait || 0); }, 0);
    return {
      route: r.name, params: r.params, section: r.section || null, ver: ver, versions: versionList(), graph: graph, work: work, now: now,
      lateCount: late.length, longestLate: longest, copies: state.copies, helpers: state.helpers,
      person: personOnThisLaptop(), thisLaptop: thisLaptop()
    };
  }

  // ---- App.watch: fetched while the screen is shown, stopped on leaving it ----
  function get(path) {
    return fetch(path, { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error(path + ' answered ' + r.status);
      return r.json();
    });
  }

  function post(path, obj) {
    return fetch(path, {
      method: 'POST', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(obj)
    }).then(function (r) {
      return r.text().then(function (t) {
        var body = null;
        try { body = JSON.parse(t); } catch (e) { /* the body is not JSON */ }
        return { status: r.status, body: body };
      });
    });
  }

  // ---- signing a saved draft with the person's passkey (shared: the Demo screen uses it) ----
  function b64u(buf) {
    var u = new Uint8Array(buf), bin = '';
    for (var i = 0; i < u.length; i++) bin += String.fromCharCode(u[i]);
    return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  function unb64u(s) {
    s = String(s).replace(/-/g, '+').replace(/_/g, '/');
    while (s.length % 4) s += '=';
    var bin = atob(s), u = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
    return u;
  }
  function refusal(r) {   // a server refusal as one plain line
    var b = r && r.body;
    if (b && (b.reason || b.headline)) return String(b.reason || b.headline);
    return 'The server answered ' + (r ? r.status : 'nothing') + '.';
  }
  // In the desktop app (window.relateDesktop.confirm is there) a change is confirmed in the app's own
  // dialog; in a browser it is signed with the passkey, and a person admitted with GitHub cannot sign at all.
  var passState = null, passAsked = false;
  function inDesktop() {
    return typeof window !== 'undefined' && !!window.relateDesktop && typeof window.relateDesktop.confirm === 'function';
  }
  function notePasskeyState(a) { passState = a && a.state ? String(a.state) : null; }
  var BROWSER_GITHUB = 'Not confirmed: this person confirms changes in the desktop app, not in a browser.';
  // The words the signing screens use (one place): `will` is the line over the text to be signed, `none` says
  // there is nothing to sign with, `desktop` is true in the app. The page asks /api/passkey once, on first use,
  // to know a browser's GitHub person, and draws again when it answers.
  function signWords() {
    var desktop = inDesktop();
    if (!desktop && !passAsked) {
      passAsked = true;
      get('/api/passkey').then(function (a) { notePasskeyState(a); redraw(); }, function () { /* no person: nothing to say */ });
    }
    if (desktop) {
      return { desktop: true, will: 'You will confirm exactly this text in the app',
        none: 'You are not admitted on this page yet, so nothing can be confirmed. Ask the team’s owner to admit you with your GitHub login.' };
    }
    if (passState === 'github') {
      return { desktop: false, github: true, will: 'You confirm changes in the desktop app, not in this browser. The app will show exactly this text',
        none: 'You confirm changes in the desktop app, so nothing can be confirmed in this browser.' };
    }
    return { desktop: false, will: 'Your passkey will confirm exactly this text',
      none: 'You have no admitted passkey on this page, so nothing can be confirmed yet.' };
  }
  // The same steps as New change's own signing: ask for the challenge, check that the statement is the
  // one the person was shown (when `shown` is given) and that the challenge is its SHA-256, ask the
  // browser's passkey to sign it, send the signature. Resolves { ok: true, outcome } (the server's
  // answer) or { ok: false, reason, passkey } (a plain reason; `passkey` is true when the reason says
  // the person has no admitted passkey on this page). It never rejects and signs only on the person's
  // own gesture at the passkey.
  function signDraft(id, shown) {
    var path = '/api/drafts/' + encodeURIComponent(id);
    function fail(reason, passkey) { return { ok: false, reason: reason, passkey: !!passkey }; }
    var text = null, got = null;
    if (inDesktop()) {   // the desktop app asks its own dialog; it resolves { ok, outcome } or { ok: false, reason }, never rejects
      var asked;
      try { asked = Promise.resolve(window.relateDesktop.confirm(id, shown)); } catch (e) { asked = Promise.reject(e); }
      return asked.then(function (r) {
        if (r && r.ok) return { ok: true, outcome: r.outcome };
        var why = r && r.reason ? String(r.reason) : 'Not confirmed: the app did not confirm the change.';
        return fail(why, /person slip/i.test(why));
      }).then(null, function (e) {
        return fail('Not confirmed: ' + (e && e.message ? e.message : 'the app did not confirm the change.'));
      });
    }
    return get('/api/passkey').then(function (a) { notePasskeyState(a); return a; }, function () { return null; }).then(function (a) {
      if (a && a.state === 'github') return fail(BROWSER_GITHUB);
      return post(path + '/challenge', {});
    }).then(function (r) {
      if (r && r.ok === false && !r.status) return r;   // the check above already failed
      if (r.status !== 200 || !r.body || !r.body.challenge) {
        var why = refusal(r);
        return fail(why, /person slip/i.test(why));
      }
      got = r.body; text = got.statement;
      if (shown != null && text !== shown) return fail('Not confirmed: the server’s statement is not the one shown.');
      if (typeof crypto === 'undefined' || !crypto.subtle || typeof TextEncoder === 'undefined') {
        return fail('Not confirmed: this browser cannot work out the statement’s fingerprint here.');
      }
      return crypto.subtle.digest('SHA-256', new TextEncoder().encode(text)).then(function (hash) {
        if (b64u(hash) !== got.challenge) return fail('Not confirmed: the statement does not match its fingerprint.');
        if (typeof navigator === 'undefined' || !navigator.credentials) return fail('Not confirmed: this browser cannot use a passkey here.');
        return navigator.credentials.get({ publicKey: {
          rpId: 'localhost', challenge: hash, userVerification: 'required',
          allowCredentials: [{ type: 'public-key', id: unb64u(got.credential) }]
        } }).then(function (cred) {
          var a = cred.response;
          return post(path + '/sign', { statement: text, assertion: {
            authenticator_data: b64u(a.authenticatorData), client_data_json: b64u(a.clientDataJSON), signature: b64u(a.signature)
          } }).then(function (s) {
            return s.status === 200 && s.body && s.body.ok ? { ok: true, outcome: s.body } : fail(refusal(s));
          });
        }, function (e) {
          return fail(e && e.name === 'NotAllowedError' ? 'Not confirmed: the passkey was not used.' :
            'Not confirmed: ' + (e && e.message ? e.message : 'the passkey was not used.'));
        });
      });
    }).then(null, function (e) {
      return fail('Not confirmed: ' + (e && e.message ? e.message : 'the server could not be reached.'));
    });
  }

  // ---- "Show proof" (shared: Research, New change, a change's "Based on"; docs/app-screens.md) ----
  // What a person reads at a glance stays on the screen; every proof detail (full address, file paths, fingerprints, ids,
  // whether the page is saved) sits behind one small button per item, closed until it is pressed. The open ones are
  // kept here by key, so a redraw keeps them open. Every text from the server is set as text.
  var proofOpen = {};
  function proofHtml(key, rows) {   // rows: [[label, html]]; the button and, when open, the rows; '' when there are none
    rows = (rows || []).filter(function (r) { return r && r[1] !== '' && r[1] != null; });
    if (!rows.length) return '';
    var on = !!proofOpen[key];
    return '<div class="pf"><button type="button" class="pf-btn" data-pf="' + esc(key) + '" aria-expanded="' + (on ? 'true' : 'false') + '">' + (on ? 'Hide proof' : 'Show proof') + '</button>' +
      (on ? '<div class="pf-body">' + rows.map(function (r) { return '<div class="pf-row"><span class="t3">' + esc(r[0]) + '</span><span class="pf-v">' + r[1] + '</span></div>'; }).join('') + '</div>' : '') + '</div>';
  }
  function hostOf(address) {   // "example.com" of an http or https address, else ''
    var m = /^https?:\/\/([^\/?#:\s]+)/i.exec(String(address == null ? '' : address).trim());
    return m ? m[1] : '';
  }
  function sourceName(address, sha) {   // the source as a short name: the address's host, "pasted page" or "the crew's own argument", else ''
    var a = String(address == null ? '' : address).trim();
    if (hostOf(a)) return hostOf(a);
    if (/^crew:/i.test(a)) return 'the crew\u2019s own argument';
    return sha ? 'pasted page' : '';
  }
  function noteProofRows(n) {   // a research note's proof: address, fingerprint, whether the page is saved, the note's id
    var a = String(n.address == null ? '' : n.address).trim(), link = /^https?:\/\/[^\s]+$/i.test(a) ? a : null;
    return [['Address', !a ? '' : (link ? '<a class="lk" href="' + esc(link) + '" target="_blank" rel="noopener noreferrer">' + esc(a) + '</a>' : esc(a))],
      ['Fingerprint (sha256)', n.sha256 ? '<span class="pf-mono">' + esc(n.sha256) + '</span>' : ''],
      ['Page', n.sha256 && n.saved != null ? (n.saved ? 'saved on this laptop' : 'not on this laptop') : ''],
      ['Note', n.id ? '<span class="pf-mono">' + esc(n.id) + '</span>' : '']];
  }
  function toggleProof(e) {   // true when the press was a "Show proof" button; the open state flips and the screen is drawn again
    var n = e && e.target && e.target.closest ? e.target.closest('[data-pf]') : null;
    if (!n) return false;
    var key = n.getAttribute('data-pf');
    proofOpen[key] = !proofOpen[key];
    redraw();
    var root = document.getElementById ? document.getElementById('root') : null;   // the button is new after the redraw: its focus stays
    var all = root && root.querySelectorAll ? root.querySelectorAll('[data-pf]') : [];
    for (var i = 0; i < all.length; i++) { if (all[i].getAttribute('data-pf') === key) { if (all[i].focus) all[i].focus(); break; } }
    return true;
  }

  // ---- folds (shared: Research, a change's "Based on"; docs/app-screens.md) ----
  // A fold is a closed line ("Evidence", "Source", "How we know") that opens its details under it. The open ones are kept
  // here by key, so a redraw keeps them open; the proof inside a fold still sits behind its own "Show proof" button.
  var foldOpen = {};
  function foldHtml(key, label, inner) {   // '' when there is nothing inside
    if (inner == null || inner === '') return '';
    var on = !!foldOpen[key];
    return '<details class="fold"' + (on ? ' open' : '') + '><summary data-fold="' + esc(key) + '">' + label + '</summary><div class="fold-b">' + inner + '</div></details>';
  }
  function toggleFold(e) {   // true when the press was a fold's line; the open state flips and the screen is drawn again
    var n = e && e.target && e.target.closest ? e.target.closest('[data-fold]') : null;
    if (!n) return false;
    if (e.preventDefault) e.preventDefault();   // the details element does not toggle itself: the state is drawn
    var key = n.getAttribute('data-fold');
    foldOpen[key] = !foldOpen[key];
    redraw();
    var root = document.getElementById ? document.getElementById('root') : null;
    var all = root && root.querySelectorAll ? root.querySelectorAll('[data-fold]') : [];
    for (var i = 0; i < all.length; i++) { if (all[i].getAttribute('data-fold') === key) { if (all[i].focus) all[i].focus(); break; } }
    return true;
  }

  // ---- the judgment cards (shared: Research, New change's review; docs/app-screens.md) ----
  // One card asks a person one question about one scoring line the AI may not score: the line in the contest's own
  // words, the evidence, Yes / No / Unsure, their own words, and Confirm, which drafts the judgment and signs it by the
  // person's own signing path (App.signDraft). `lines` is `scorecard.lines` of GET /api/research; `refresh` reads that
  // answer again; `redraw` draws the screen. Every text from the server is set as text. A screen makes one set with
  // judgeCards(...) when it mounts, draws with .card / .cards, and passes its clicks and typing to .click / .input.
  var ANSWER_WORD = { yes: 'Yes', no: 'No', unsure: 'Unsure' };
  var ANSWER_MARK = { yes: '✓', no: '✗', unsure: '?' };
  var KIND_WORD = { checkable: 'Checkable', judgment: 'Judgment', mixed: 'Mixed' };
  var EVIDENCE_GROUPS = [['for', 'For'], ['against', 'Against'], ['about', 'About'], ['rivals', 'Rival entries']];
  var WORDS_MAX = 2000, EVIDENCE_MAX = 20;
  function oneLine(t) { return String(t == null ? '' : t).replace(/[\u0000-\u001f\u007f\u0085\u2028\u2029]+/g, ' '); }
  function judgeKind(l) { return l && KIND_WORD[l.kind] ? l.kind : 'judgment'; }   // a line with no tag counts as a judgment line
  function askedLines(sc) {   // the lines a person judges: judgment and mixed
    return ((sc && sc.lines) || []).filter(function (l) { return l && l.id && judgeKind(l) !== 'checkable'; });
  }
  function evidenceIds(l) {   // every note id on the card, sorted, none twice, at most 20
    var seen = {}, out = [];
    EVIDENCE_GROUPS.forEach(function (g) {
      (((l.evidence || {})[g[0]]) || []).forEach(function (n) { if (n && n.id && !seen[n.id]) { seen[n.id] = 1; out.push(String(n.id)); } });
    });
    return out.sort().slice(0, EVIDENCE_MAX);
  }
  function answerLine(j) {   // "✓ Yes" and who and when, as words
    return '<span class="jc-ans"><span aria-hidden="true">' + esc(ANSWER_MARK[j.answer] || '') + '</span> ' + esc(ANSWER_WORD[j.answer] || j.answer) + '</span>';
  }
  function judgeCards(o) {
    var st = { pick: {}, words: {}, busy: {}, foot: {}, done: {}, reopen: {} };
    function lineOf(id) {
      var f = null;
      ((o.lines() || [])).forEach(function (l) { if (l && l.id === id) f = l; });
      return f;
    }
    function ready(l) { return !!st.pick[l.id] && oneLine(st.words[l.id]).trim() !== ''; }
    function question(l) { var q = l.question || (l.card && l.card.question); return q ? String(q) : 'Is this actually ' + String(l.name || 'good').toLowerCase() + '?'; }
    function evidenceHtml(l) {
      var h = '', counts = [];
      EVIDENCE_GROUPS.forEach(function (g) {
        var list = ((l.evidence || {})[g[0]]) || [];
        if (!list.length) return;
        counts.push(g[1] + ' ' + list.length);
        h += '<div class="jc-eg"><span class="jc-egn">' + g[1] + '</span><span class="jc-egl">';
        list.forEach(function (n) {   // an item's source details, when the answer has any, sit behind its "Show proof" button
          var src = sourceName(n.address, n.sha256), pf = proofHtml('ev:' + l.id + ':' + n.id, noteProofRows(n).slice(0, 3));
          h += '<span class="jc-evw"><span class="jc-ev" role="link" tabindex="0" data-go="#/research/' + esc(encodeURIComponent(n.id)) + '"><span class="jc-et">' + esc(n.title || n.id) + '</span>' +
            (n.summary ? '<span class="jc-es t2">' + esc(n.summary) + '</span>' : '') + (src ? '<span class="jc-es t3">' + esc(src) + '</span>' : '') + '</span>' + pf + '</span>';
        });
        h += '</span></div>';
      });
      if (!h) return '<div class="jc-eg t3">No notes yet on this line.</div>';
      return o.fold ? foldHtml('evd:' + l.id, 'Evidence: ' + esc(counts.join(' \u00b7 ')), h) : h;   // `fold`: the evidence sits behind "Evidence"
    }
    function head(l) {
      return '<div class="jc-h"><span class="jc-n">' + esc(l.name) + '</span><span class="tag">' + esc(l.points) + ' points</span><span class="tag">' + esc(KIND_WORD[judgeKind(l)]) + '</span></div>';
    }
    function foldedHtml(l, j, pending) {
      var by = j.by ? personName(j.by) : '', at = j.at ? clockTime(j.at) : '';
      var h = '<div class="jc-card jc-done" data-line="' + esc(l.id) + '">' + head(l) + '<div class="jc-a">' + answerLine(j) + '</div>' +
        '<div class="jc-w">' + esc(j.words) + '</div><div class="s12 t3">' + (pending ? 'Confirmed. This page reads it back in a moment.' :
        (by ? 'By ' + esc(by) : '') + (at ? (by ? ' at ' : 'At ') + esc(at) : '') + '.') + '</div><div class="acts jc-act">' +
        '<span class="btn sm ghost" data-jc="reopen" data-line="' + esc(l.id) + '">Change my answer</span>';
      if (!pending && j.answer === 'no' && j.id) {
        h += '<span class="btn sm" data-go="' + changeHref('/judgment/' + esc(encodeURIComponent(j.id))) + '">Open in ' + changeIn() + '</span>';   // stand-in words (picks page)
      }
      return h + '</div></div>';
    }
    function openHtml(l) {
      var id = l.id, pick = st.pick[id], busy = !!st.busy[id], j = l.judgment;
      var q = '<div class="jc-q">' + esc(question(l)) + '</div>', w = '<div class="jc-words">' + esc(l.words) + '</div>';
      var h = '<div class="jc-card" data-line="' + esc(id) + '">' + head(l) + (o.fold ? q + w + evidenceHtml(l) : w + evidenceHtml(l) + q) +   // `fold`: the question leads, then its words and the folded evidence
        '<div class="jc-picks" role="radiogroup" aria-label="Your answer">';
      ['yes', 'no', 'unsure'].forEach(function (a) {
        var on = pick === a;
        h += '<span class="btn sm jc-pick' + (on ? ' on' : '') + '" role="radio" aria-checked="' + (on ? 'true' : 'false') + '" data-jc="pick" data-line="' + esc(id) + '" data-answer="' + a + '">' +
          (on ? '<span aria-hidden="true">' + ANSWER_MARK[a] + '</span>' : '') + ANSWER_WORD[a] + '</span>';
      });
      h += '</div><textarea class="jc-in" rows="2" maxlength="' + WORDS_MAX + '" data-jf="' + esc(id) + '" placeholder="In your own words" aria-label="Your own words">' + esc(st.words[id] || '') + '</textarea>';
      if (j && l.waiting) h += '<div class="s12 t3">Your last answer, ' + esc(ANSWER_WORD[j.answer] || j.answer) + ', is older than the newest evidence. Confirm replaces it.</div>';
      if (st.foot[id]) h += '<div class="note jc-foot">' + esc(st.foot[id]) + '</div>';
      else if (!ready(l)) h += '<div class="s12 t3 jc-hint">Pick Yes, No or Unsure and write your own words, then Confirm.</div>';
      h += '<div class="acts jc-act"><span class="btn pri' + (busy || !ready(l) ? ' off' : '') + '"' + (busy || !ready(l) ? ' aria-disabled="true"' : '') + ' data-jc="confirm" data-line="' + esc(id) + '">Confirm</span></div></div>';
      return h;
    }
    function card(l) {
      var local = st.done[l.id];
      if (local && !st.reopen[l.id]) {
        var j = l.judgment && !l.waiting ? l.judgment : null;
        if (j) return foldedHtml(l, j, false);   // read back: the server's own answer (the entry stays, so the section stays for this visit)
        return foldedHtml(l, { answer: local.answer, words: local.words }, true);
      }
      if (l.judgment && !l.waiting && !st.reopen[l.id]) return foldedHtml(l, l.judgment, false);
      return openHtml(l);
    }
    function confirm(id) {
      var l = lineOf(id);
      if (!l || st.busy[id] || !ready(l)) return;
      var answer = st.pick[id], words = oneLine(st.words[id]).trim();
      var body = { line: id, answer: answer, words: words, evidence: evidenceIds(l) };
      if (l.judgment && l.judgment.id) body.replaces = l.judgment.id;
      if (l.card && l.card.id) body.card = l.card.id;
      st.busy[id] = true; st.foot[id] = null;
      o.redraw();
      function fail(t) { st.foot[id] = t; }
      post('/api/judgments/drafts', body).then(function (r) {
        if (!(r.status === 201 && r.body && r.body.id && typeof r.body.statement === 'string')) { fail(refusal(r)); return null; }
        var s = null;
        try { s = JSON.parse(r.body.statement); } catch (e) { s = null; }
        if (!s || s.what !== 'judgment' || s.line !== id || s.answer !== answer || s.words !== words ||
            JSON.stringify(s.evidence || []) !== JSON.stringify(body.evidence) || (s.replaces || '') !== (body.replaces || '')) {
          fail('Not confirmed: the server’s draft is not the answer shown.'); return null;
        }
        return window.App.signDraft(r.body.id, r.body.statement).then(function (res) {
          if (res.ok) {
            st.done[id] = { answer: answer, words: words }; delete st.reopen[id]; delete st.pick[id]; delete st.words[id];
            if (o.refresh) o.refresh();
          } else if (res.passkey) fail(signWords().none);
          else fail(res.reason);
        });
      }, function () { fail('The server could not be reached.'); }).then(function () { st.busy[id] = false; o.redraw(); });
    }
    return {
      st: st, card: card, askedLines: askedLines, evidenceIds: evidenceIds,
      waiting: function (lines) { return lines.filter(function (l) { return l.waiting && !st.done[l.id]; }); },
      cards: function (lines) { return lines.map(card).join(''); },
      click: function (e) {   // true when the press was one of the cards' controls
        var n = e.target && e.target.closest ? e.target.closest('[data-jc]') : null;
        if (!n) return false;
        var a = n.getAttribute('data-jc'), id = n.getAttribute('data-line');
        if (a === 'pick') { st.pick[id] = n.getAttribute('data-answer'); st.foot[id] = null; o.redraw(); }
        else if (a === 'confirm') confirm(id);
        else if (a === 'reopen') {
          var l = lineOf(id);
          st.reopen[id] = true; delete st.done[id];
          if (l && l.judgment) { st.pick[id] = l.judgment.answer; st.words[id] = l.judgment.words; }
          o.redraw();
        }
        return true;
      },
      input: function (e) {   // true when the typing was in a card's box
        var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-jf') : null;
        if (f == null) return false;
        st.words[f] = oneLine(t.value).slice(0, WORDS_MAX); st.foot[f] = null;
        o.redraw();
        return true;
      }
    };
  }
  // A redraw replaces the screen's HTML; this keeps the focus (and the caret) in a card's box, and on the same fold line or
  // "Show proof" button (found again by its key), across it.
  function keepJudgeFocus(el, draw) {
    var act = typeof document !== 'undefined' ? document.activeElement : null;
    var key = act && act.getAttribute ? act.getAttribute('data-jf') : null, s0, s1;
    var attr = null, again = null;
    if (key != null) { s0 = act.selectionStart; s1 = act.selectionEnd; }
    else if (act && act.getAttribute) {
      attr = act.getAttribute('data-fold') != null ? 'data-fold' : act.getAttribute('data-pf') != null ? 'data-pf' : null;
      if (attr) again = act.getAttribute(attr);
    }
    draw();
    if (key != null && el.querySelector) {
      var n = el.querySelector('[data-jf="' + key + '"]');
      if (n) { n.focus(); try { n.setSelectionRange(s0, s1); } catch (e) { /* not a text field */ } }
    } else if (attr && el.querySelectorAll) {
      var all = el.querySelectorAll('[' + attr + ']');
      for (var i = 0; i < all.length; i++) { if (all[i].getAttribute(attr) === again) { if (all[i].focus && all[i] !== act) all[i].focus(); break; } }
    }
  }

  function watch(path, everyMs, onAnswer) {
    var w = { stopped: false, answer: null };
    function tick() {
      if (w.stopped) return;
      get(path).then(function (json) {
        if (w.stopped) return;
        w.answer = json;
        if (onAnswer) onAnswer(json);
        redraw();
      }).catch(function () { /* keep the last good answer */ }).then(function () {
        if (!w.stopped) setTimeout(tick, everyMs);
      });
    }
    w.stop = function () { w.stopped = true; };
    w.last = function () { return w.answer; };
    current.watches.push(w);
    tick();
    return w;
  }

  function stopWatches() {
    current.watches.forEach(function (w) { w.stop(); });
    current.watches = [];
  }

  // ---- the side bar and the top bar ----
  function navItem(key, icon, label, count, active) {
    return '<div class="ni' + (active ? ' act' : '') + '" data-go="#/' + key + '">' + ico(icon) + label +
      '<span class="cnt">' + count + '</span></div>';
  }

  function displayName() {   // the product's name as the page server wrote it into the page (name.py's DISPLAY_NAME)
    var m = document.querySelector && document.querySelector('meta[name="display-name"]');
    return m && m.getAttribute('content') || '';
  }

  function sidebarHtml(ctx, nav) {
    var ver = ctx.ver;
    var idea = ver && ver.idea ? ver.idea : '';
    var nHelpers = state.helpers && state.helpers.helpers ? state.helpers.helpers.filter(function (h) { return !endedFor(h, ver); }).length :
      (ctx.graph ? (ctx.graph.paths || []).length : null);
    var dot = ctx.lateCount > 0 ? '<span class="dot attn"></span>' : '';
    var brand = displayName() || appName();   // the product's name top left; the project's own name sits quietly under it
    var h = '<div class="ws"><span class="wsav"><img src="' + BRAND_MARK + '" alt=""></span><b>' + esc(brand) + '</b>' +
      '</div>' + (idea ? '<div class="wsp">' + esc(idea) + '</div>' : '');
    var seven = switchOn('tabs_seven');
    if (seven) {   // seven rows; the rest of the old rows are sections of these screens (Settings has its own gear below)
      if (switchOn('talk')) h += navItem('talk', ICON.talk, 'Talk', '', nav === 'talk');
      h += navItem('event', ICON.event, 'Event', '', nav === 'event');
      h += navItem('product', ICON.product, 'Product', '', nav === 'product');
      if (switchOn('pins')) h += navItem('design', ICON.pins, 'Design', '', nav === designScreen());
      if (switchOn('research')) h += navItem('research', ICON.research, 'Research', '', nav === 'research');
      h += navItem('agents', ICON.helpers, 'Agents', dot + (nHelpers == null ? '' : nHelpers), nav === 'helpers');
      h += navItem('graph', ICON.graph, 'Graph', '', nav === 'graph');
    } else {
    if (switchOn('talk')) h += navItem('talk', ICON.talk, 'Talk', '', nav === 'talk');
    h += navItem('event', ICON.event, 'Event', '', nav === 'event');
    h += navItem('product', ICON.product, 'Product', '', nav === 'product');
    h += navItem('demo', ICON.demo, 'Demo', '', nav === 'demo');
    if (switchOn('pins')) h += navItem('pins', ICON.pins, 'Pins', '', nav === 'pins');   // stand-in words (picks page)
    h += navItem('notes', ICON.notes, 'Notes', '', nav === 'notes');
    if (switchOn('research')) h += navItem('research', ICON.research, 'Research', '', nav === 'research');
    h += navItem('helpers', ICON.helpers, 'AI helpers', dot + (nHelpers == null ? '' : nHelpers), nav === 'helpers');
    if (switchOn('overnight') && !switchOn('orchestrator_decides')) h += navItem('agents', ICON.agents, 'Agents', '', nav === 'agents');
    if (switchOn('work_list') && !switchOn('orchestrator_decides')) h += navItem('work', ICON.work, 'Work list', '', nav === 'work');   // stand-in words (picks page)
    if (switchOn('team_calls')) h += navItem('rights', ICON.rights, 'Rights', '', nav === 'rights');   // stand-in words (picks page)
    h += navItem('graph', ICON.graph, 'Graph', '', nav === 'graph');
    }
    var laptops = [];
    var c = state.copies;
    if (c) {
      // a played session's copy (replay_of) is a viewer: the laptop it replays is listed in its place as this laptop
      var here = thisLaptop();
      laptops.push({ name: here, here: true });
      (c.others || []).forEach(function (o) {   // the played copy's own name is never another laptop, and each laptop is listed once
        if (o.copy !== here && o.copy !== c.copy && !laptops.some(function (l) { return l.name === o.copy; })) laptops.push({ name: o.copy, here: false });
      });
    }
    h += '<div class="sec">Laptops</div>';
    laptops.forEach(function (l) {
      h += '<div class="lap"><span class="dot"' + (window.App && window.App.personSwatch ? ' style="background:' + window.App.personSwatch(l.name) + '"' : '') + '></span>' + esc(l.name) +
        (l.here ? '<span class="st">this laptop</span>' : '') + '</div>';
    });
    if (switchOn('invite') && window.Invite) h += Invite.sidebar(state);
    h += '<span class="grow"></span>';
    var gear = seven ? '<button type="button" class="gear' + (nav === 'settings' ? ' act' : '') + '" data-go="#/settings" aria-label="Settings" title="Settings">' +
      ico(ICON.gear) + '</button>' : '';   // stand-in words (picks page): the gear's name is Settings
    if (ctx.person) {
      h += '<div class="me">' + avatar(first(personName(ctx.person))) + esc(personName(ctx.person)) +
        '<span class="st">you</span>' + gear + '</div>';
    } else if (seven) h += '<div class="me">' + gear + '</div>';
    h += '<div class="foot"><span>' + (c ? 'Synced across ' + plural(laptops.length, 'laptop', 'laptops') : '') +
      '</span></div>';
    if (window.Sky && !seven) h += window.Sky.switchHtml();   // "Sky behind the app" (sky.js)
    return h;
  }

  // ---- the page ----
  var els = {};
  function build() {
    var root = document.getElementById('root');
    root.innerHTML =
      '<section class="screen">' + (window.Sky ? window.Sky.layersHtml() : '') + '<aside class="sb" id="sb"></aside><div class="main">' +
      '<header class="tb" id="tb"></header><div class="scr" id="scr"></div></div></section>';
    ['sb', 'tb', 'scr'].forEach(function (id) { els[id] = document.getElementById(id); });
    if (window.Sky) window.Sky.mount();   // the sky behind the app, its clock and its switch
    root.addEventListener('click', function (e) {   // every link inside a screen is an element with data-go
      if (toggleFold(e)) return;
      if (copyPress(e)) return;
      if (toggleProof(e)) return;   // a "Show proof" button sits inside cards that are links: it opens its proof and goes nowhere
      var n = e.target && e.target.closest ? e.target.closest('[data-go]') : null;
      if (n) go(n.getAttribute('data-go'));
    });
  }

  function go(hash) { location.hash = hash; }

  // The Talk dock's one mount (talk-dock.js, the switch `talk`): the panel lives in this element, inside the main
  // card under the top bar. Moving the chat elsewhere later means changing this function alone. Made only once the
  // switch is on, so with it off the page has no trace of it.
  function talkHost() {
    if (!els.td) {
      var h = document.getElementById('td');
      if (!h && els.scr && els.scr.parentNode && document.createElement) {
        h = document.createElement('div'); h.id = 'td'; els.scr.parentNode.appendChild(h);
      }
      els.td = h;
    }
    return els.td;
  }

  function guard(what, f) {
    try { return f(); } catch (e) { console.error(what + ' failed: ' + e); return undefined; }
  }

  function enter(name, ctx) {   // leave the shown screen and enter the one named
    var old = screens[current.name];
    stopWatches();
    if (old && old.built && old.unmount) guard(current.name + '.unmount', function () { old.unmount(els.scr); });
    current = { name: name, watches: [] };
    els.scr._html = undefined;
    els.scr.innerHTML = '';
    var def = screens[name];
    if (def && def.built && def.mount) guard(name + '.mount', function () { def.mount(els.scr, ctx); });
  }

  // Draw the frame and the shown screen from the last good answers.
  function draw() {
    if (!els.sb) return;
    var to = newRoute(location.hash);
    if (to) { location.replace(to); return; }   // an old New change address is Talk's change, in place of the history entry
    var r = resolveRoute();
    var def = screens[r.name];
    var ctx = makeCtx(r);
    if (window.Sky) guard('sky', function () { window.Sky.update(ctx, cannotHearId); });   // the little things: a shooting star when the last helper hears
    if (current.name !== r.name) { cameFrom = current.name; enter(r.name, ctx); }
    if (window.App && window.App.talkDock) {   // the chat's dock (talk-dock.js): drawn only while its switch is on
      if (switchOn('talk')) { var th = talkHost(); if (th) guard('talkDock', function () { window.App.talkDock.frame(th, ctx); }); }
      else if (els.td) guard('talkDock', function () { window.App.talkDock.off(els.td); });
    }
    setHtml(els.sb, sidebarHtml(ctx, def ? def.nav : ''));
    setHtml(els.tb, def && def.topbar ? guard(r.name + '.topbar', function () { return def.topbar(ctx); }) || '' : '');
    if (!def) return;
    if (!def.built) { setHtml(els.scr, ''); return; }   // a screen not built draws nothing
    if (def.draw) guard(r.name + '.draw', function () { def.draw(els.scr, ctx); });
  }
  function redraw() { draw(); }

  // ---- fetching: a failed fetch keeps the last good answer and shows nothing new ----
  function pollChanges() {
    get('/api/changes').then(function (c) {
      state.changes = c;
      draw();
      var v = drawnVersion();
      if (!v) return null;
      return get('/api/graph?version=' + encodeURIComponent(v.id)).then(function (g) {
        state.graph = g;
        draw();
      });
    }).catch(function () { /* keep the last good answer */ }).then(function () {
      setTimeout(pollChanges, CHANGES_EVERY_MS);
    });
  }

  function pollSlow() {
    Promise.all([
      get('/api/switches').then(function (j) { state.switches = j && typeof j === 'object' ? j : {}; },
        function () {}),   // a failed read keeps the last good answer
      get('/api/helpers').then(function (h) { state.helpers = h; }, function () {}),
      get('/api/copies').then(function (c) { state.copies = c; state.copiesAt = performance.now(); }, function () {})
    ]).then(function () {
      draw();   // one clock reading for the top bar, the screen and the drawing
      setTimeout(pollSlow, SLOW_EVERY_MS);
    });
  }

  // ---- Overturn: a person's own words against a helper's decided line or said-back line ----
  // One small box shared by the Product, AI helpers and change screens. `o.redraw()` draws the screen again;
  // `o.refresh()` asks for its data again. A press on Overturn opens the box (1 to 300 characters); Confirm posts
  // the draft and confirms it through signDraft, like the judgment cards. Typed text is shown only through esc.
  var OVERTURN_MAX = 300;
  function overturns(o) {
    var st = { open: {}, words: {}, busy: {}, foot: {}, done: {} };
    function ready(t) { var w = oneLine(st.words[t]).trim(); return w !== '' && w.length <= OVERTURN_MAX; }
    function doneHtml(j) {
      var by = j.by ? personName(j.by) : '', at = j.at ? clockTime(j.at) : '';
      return '<div class="ovt-done s12 t2">Overturned' + (by ? ' by ' + esc(by) : '') + (at ? ' at ' + esc(at) : '') +
        ': <span class="ovt-w">“' + esc(j.words) + '”</span></div>';
    }
    function box(target, overturned) {
      if (!target) return '';
      if (overturned && typeof overturned === 'object' && typeof overturned.words === 'string') return doneHtml(overturned);
      if (st.done[target] != null) return doneHtml({ words: st.done[target] });
      var id = esc(target);
      if (!st.open[target]) {
        return '<div class="ovt"><button type="button" class="btn sm" data-ov="open" data-target="' + id + '">Overturn</button></div>';
      }
      var busy = !!st.busy[target];
      return '<div class="ovt"><textarea class="ovt-in" rows="2" maxlength="' + OVERTURN_MAX + '" data-jf="ov:' + id +
        '" placeholder="What you want instead, in your own words" aria-label="What you want instead">' + esc(st.words[target] || '') + '</textarea>' +
        (st.foot[target] ? '<div class="note ovt-foot">' + esc(st.foot[target]) + '</div>' : '') +
        '<div class="acts ovt-act"><button type="button" class="btn sm pri' + (busy || !ready(target) ? ' off' : '') + '"' + (busy || !ready(target) ? ' aria-disabled="true"' : '') + ' data-ov="confirm" data-target="' + id +
        '">Confirm</button><button type="button" class="btn sm ghost' + (busy ? ' off' : '') + '" data-ov="cancel" data-target="' + id + '">Cancel</button></div></div>';
    }
    function confirm(target) {
      if (st.busy[target] || !ready(target)) return;
      var words = oneLine(st.words[target]).trim();
      st.busy[target] = true; st.foot[target] = null;
      o.redraw();
      function fail(t) { st.foot[target] = t; }
      post('/api/overturns/drafts', { target: target, words: words }).then(function (r) {
        if (!(r.status === 201 && r.body && r.body.id && typeof r.body.statement === 'string')) { fail(refusal(r)); return null; }
        var s = null;
        try { s = JSON.parse(r.body.statement); } catch (e) { s = null; }
        if (!s || s.what !== 'overturn' || s.target !== target || s.words !== words) {
          fail('Not confirmed: the server’s draft is not what you wrote.'); return null;
        }
        return window.App.signDraft(r.body.id, r.body.statement).then(function (res) {
          if (res.ok) {
            st.done[target] = words; delete st.open[target]; delete st.words[target];
            if (o.refresh) o.refresh();
          } else if (res.passkey) fail(signWords().none);
          else fail(res.reason);
        });
      }, function () { fail('The server could not be reached.'); }).then(function () { st.busy[target] = false; o.redraw(); });
    }
    return {
      st: st, box: box,
      click: function (e) {   // true when the press was one of the box's controls
        var n = e.target && e.target.closest ? e.target.closest('[data-ov]') : null;
        if (!n) return false;
        var a = n.getAttribute('data-ov'), t = n.getAttribute('data-target');
        if (a === 'open') { st.open[t] = true; st.foot[t] = null; o.redraw(); }
        else if (a === 'cancel') { if (!st.busy[t]) { delete st.open[t]; delete st.words[t]; st.foot[t] = null; o.redraw(); } }
        else if (a === 'confirm') confirm(t);
        return true;
      },
      input: function (e) {   // true when the typing was in an Overturn box
        var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-jf') : null;
        if (f == null || f.indexOf('ov:') !== 0) return false;
        st.words[f.slice(3)] = oneLine(t.value).slice(0, OVERTURN_MAX); st.foot[f.slice(3)] = null;
        o.redraw();
        return true;
      }
    };
  }

  // The first plan (#/first-plan, switch `app_setup`): drawn by screen-firstplan.js's window.FirstPlan when it exists. With the
  // switch off, or no FirstPlan, its address opens what an unknown address opens. No side bar row.
  var firstPlan = {
    nav: '',
    unknownWhenOff: true,
    draw: function (el, ctx) { if (window.FirstPlan && window.FirstPlan.draw) window.FirstPlan.draw(el, ctx); }
  };
  Object.defineProperty(firstPlan, 'built', { get: function () { return switchOn('app_setup') && Boolean(window.FirstPlan); }, enumerable: true });
  screen('first-plan', firstPlan);

  window.App = {
    overturns: overturns,
    cameFrom: function () { return cameFrom; },
    routeSection: function () { return resolveRoute().section; },   // 'demo' on Event opened from #/demo, 'rights' on Settings opened from #/rights, else null
    designScreen: designScreen,
    reviewHref: function (run, n) { return '#/review/' + encodeURIComponent(run) + '/' + encodeURIComponent(n); },   // the review of one agent's part
    screen: screen, screenDef: screenDef, watch: watch, get: get, post: post, signDraft: signDraft, noConfirmLine: noConfirmLine, signWords: signWords, inDesktop: inDesktop, BROWSER_GITHUB: BROWSER_GITHUB, go: go, redraw: redraw, switchOn: switchOn, changeHref: changeHref, changeIn: changeIn, judgeCards: judgeCards, keepJudgeFocus: keepJudgeFocus,
    util: {
      noHooks: noHooks, endedFor: endedFor, endedPill: endedPill, noHooksLine: noHooksLine, noHooksLead: noHooksLead, notHeardWords: notHeardWords, noHooksPill: noHooksPill,
      esc: esc, ico: ico, ICON: ICON, setHtml: setHtml, clockTime: clockTime, dur: dur, plural: plural,
      cutShort: cutShort, first: first, personName: personName, programName: programName, isMine: isMine, thisLaptop: thisLaptop,
      ownerOf: ownerOf, helperLetter: helperLetter, avatar: avatar, pill: pill, versionNumber: versionNumber,
      topRight: topRight, copyButtonHtml: copyButtonHtml, pointerMode: pointerMode, onPointer: onPointer, onAnyKey: onAnyKey, flagWords: flagWords, proofHtml: proofHtml, foldHtml: foldHtml, noteProofRows: noteProofRows, sourceName: sourceName, hostOf: hostOf, judgeKind: judgeKind, askedLines: askedLines, KIND_WORD: KIND_WORD, ANSWER_WORD: ANSWER_WORD, ANSWER_MARK: ANSWER_MARK
    }
  };

  // The screens register themselves as their scripts load (after this one); the first draw waits for them.
  function start() {
    build();
    window.addEventListener('hashchange', draw);
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && e.target && e.target.closest) {   // a focused link made of a span opens like a press
        var n = e.target.closest('[role="link"][data-go]');
        if (n) { e.preventDefault(); go(n.getAttribute('data-go')); return; }
      }
      onKeyC(e);
    });
    if (document.fonts && document.fonts.addEventListener) {   // the text face loads late: the Graph's labels are measured again in it
      document.fonts.addEventListener('loadingdone', function () {
        if (window.Bloom && window.Bloom.fontsChanged) window.Bloom.fontsChanged();
        draw();
      });
    }
    draw();
    pollChanges();
    pollSlow();
    setInterval(draw, CLOCK_TICK_MS);   // the helpers' seconds keep time with the top bar
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else setTimeout(start, 0);
})();
