// The app's frame (docs/app-screens.md): the side bar, the top bar, the routes, the polling, and
// window.App, which every screen-*.js registers with. A classic script, no outside library. Every
// word is a fixed word of the design or a value read from the page server; where the data lacks a
// value, the slot is left out. Each screen's own drawing lives in its screen-*.js file.
(function () {
  'use strict';

  var LATE_AFTER_S = 30;   // a helper not heard this many seconds after signing is late
  var CHANGES_EVERY_MS = 1000;
  var SLOW_EVERY_MS = 2000;
  var NOT_BUILT = '<div class="nb note">This screen is not built yet.</div>';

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
  function first(text) { return text ? String(text).trim().charAt(0).toUpperCase() : ''; }
  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
  function cutShort(text) {   // "Volunteers sign up by text…"
    text = String(text || '').trim();
    if (text.length <= 28) return text;
    var cut = text.slice(0, 28), at = cut.lastIndexOf(' ');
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
  function topRight(searchLabel) {   // the design's right side of the top bar
    return '<div class="searchbox inert">' + ico(ICON.search) + '<span>' + esc(searchLabel) +
      '</span><span class="grow"></span><kbd>/</kbd></div>' +
      '<span class="ib inert">' + ico(ICON.braces) + '</span>' +
      '<span class="btn" data-go="#/new">' + ico(ICON.plus) + 'New change<kbd>C</kbd></span>';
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
  function thisLaptop() {        // a played session's copy is a viewer: the laptop it replays is this laptop
    var c = state.copies;
    return c ? (c.replay_of || c.copy || null) : null;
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
  var LINE_OF = { stop: 'Stopped after ', warned: 'Warned after ', go: 'Carried on after ' };

  function worked(ver, graph, now) {
    var verAt = ms(ver.at);
    var elapsed = (now != null && verAt != null) ? Math.max(0, (now - verAt) / 1000) : null;
    var views = {}, rows = [];
    (graph.paths || []).forEach(function (p) {
      var kind, line, wait = null;
      var heardAt = ms(p.heard_at);
      if (p.lit && KIND_OF[p.answer]) {
        kind = KIND_OF[p.answer];
        var after = (heardAt != null && verAt != null) ? Math.max(0, (heardAt - verAt) / 1000) : null;
        line = after == null ? WORD_OF[kind] : LINE_OF[kind] + dur(after);
        wait = after;
      } else if (elapsed != null && elapsed >= LATE_AFTER_S) {
        kind = 'late'; line = 'Not heard for ' + dur(elapsed); wait = elapsed;
      } else {
        kind = 'soon'; line = 'Not heard yet'; wait = elapsed;
      }
      views[p.helper] = { kind: kind, line: line };
      rows.push({ helper: p.helper, path: p, kind: kind, wait: wait, line: line });
    });
    return { views: views, rows: rows, elapsed: elapsed, lateAfterS: LATE_AFTER_S };
  }

  // ---- screens and routes ----
  var screens = {};
  var current = { name: null, watches: [] };
  var ROUTE_NAMES = { product: 1, change: 1, helpers: 1, 'new': 1, notes: 1, graph: 1, demo: 1, event: 1, research: 1 };

  function screen(name, def) { screens[name] = def || {}; }
  function screenDef(name) {   // the registered definition, so a screen's plain functions can hang on it and tests reach them
    return Object.prototype.hasOwnProperty.call(screens, name) ? screens[name] : null;
  }

  function defaultRoute() {
    return screens.product && screens.product.built ? 'product' : 'graph';
  }

  // The route from the hash: { name, params }. An empty or unknown hash opens Product when it is
  // built, otherwise Graph.
  function resolveRoute() {
    var h = location.hash || '';
    var m = /^#\/([^\/?]+)((?:\/[^\/]*)*)$/.exec(h);
    if (m && Object.prototype.hasOwnProperty.call(ROUTE_NAMES, m[1]) && screens[m[1]]) {
      try {
        var rest = m[2].replace(/^\//, '').replace(/\/$/, '');   // "#/helpers/" has no params
        var params = rest === '' ? [] : rest.split('/').map(decodeURIComponent);
        return { name: m[1], params: params };
      } catch (e) { /* a malformed hash is an unknown one */ }
    }
    return { name: defaultRoute(), params: [] };
  }

  function makeCtx(r) {
    var ver = drawnVersion();
    var graph = ver && state.graph && state.graph.version === ver.id ? state.graph : null;
    var now = sessionNow();
    var work = ver && graph ? worked(ver, graph, now) : null;
    var late = work ? work.rows.filter(function (x) { return x.kind === 'late'; }) : [];
    var longest = late.reduce(function (m, x) { return Math.max(m, x.wait || 0); }, 0);
    return {
      route: r.name, params: r.params, ver: ver, versions: versionList(), graph: graph, work: work, now: now,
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
  var BROWSER_GITHUB = 'Not signed: this person confirms changes in the desktop app, not in a browser.';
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
        none: 'You confirm changes in the desktop app, so nothing can be signed in this browser.' };
    }
    return { desktop: false, will: 'Your passkey will sign exactly this text',
      none: 'You have no admitted passkey on this page, so nothing can be signed yet.' };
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
        var why = r && r.reason ? String(r.reason) : 'Not signed: the app did not confirm the change.';
        return fail(why, /person slip/i.test(why));
      }).then(null, function (e) {
        return fail('Not signed: ' + (e && e.message ? e.message : 'the app did not confirm the change.'));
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
      if (shown != null && text !== shown) return fail('Not signed: the server’s statement is not the one shown.');
      if (typeof crypto === 'undefined' || !crypto.subtle || typeof TextEncoder === 'undefined') {
        return fail('Not signed: this browser cannot work out the statement’s fingerprint here.');
      }
      return crypto.subtle.digest('SHA-256', new TextEncoder().encode(text)).then(function (hash) {
        if (b64u(hash) !== got.challenge) return fail('Not signed: the statement does not match its fingerprint.');
        if (typeof navigator === 'undefined' || !navigator.credentials) return fail('Not signed: this browser cannot use a passkey here.');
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
          return fail(e && e.name === 'NotAllowedError' ? 'Not signed: the passkey was not used.' :
            'Not signed: ' + (e && e.message ? e.message : 'the passkey was not used.'));
        });
      });
    }).then(null, function (e) {
      return fail('Not signed: ' + (e && e.message ? e.message : 'the server could not be reached.'));
    });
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

  function sidebarHtml(ctx, nav) {
    var ver = ctx.ver;
    var idea = ver && ver.idea ? ver.idea : '';
    var nHelpers = state.helpers && state.helpers.helpers ? state.helpers.helpers.length :
      (ctx.graph ? (ctx.graph.paths || []).length : null);
    var dot = ctx.lateCount > 0 ? '<span class="dot attn"></span>' : '';
    var h = '<div class="ws"><span class="wsav">' + esc(first(idea)) + '</span><b>' + esc(idea) + '</b>' +
      ico(ICON.chevron) + '<span class="grow"></span><span class="ib inert">' + ico(ICON.search) +
      '</span><span class="ib inert">' + ico(ICON.pencil) + '</span></div>';
    h += navItem('event', ICON.event, 'Event', '', nav === 'event');
    h += navItem('product', ICON.product, 'Product', '', nav === 'product');
    h += navItem('demo', ICON.demo, 'Demo', '', nav === 'demo');
    h += navItem('notes', ICON.notes, 'Notes', '', nav === 'notes');
    if (switchOn('research')) h += navItem('research', ICON.research, 'Research', '', nav === 'research');
    h += navItem('helpers', ICON.helpers, 'AI helpers', dot + (nHelpers == null ? '' : nHelpers), nav === 'helpers');
    h += navItem('graph', ICON.graph, 'Graph', '', nav === 'graph');
    var laptops = [];
    var c = state.copies;
    if (c) {
      // a played session's copy (replay_of) is a viewer: the laptop it replays is listed in its place as this laptop
      var here = thisLaptop();
      laptops.push({ name: here, here: true });
      (c.others || []).forEach(function (o) { if (o.copy !== here) laptops.push({ name: o.copy, here: false }); });
    }
    h += '<div class="sec">Laptops</div>';
    laptops.forEach(function (l) {
      h += '<div class="lap"><span class="dot"></span>' + esc(l.name) +
        (l.here ? '<span class="st">this laptop</span>' : '') + '</div>';
    });
    h += '<span class="grow"></span>';
    if (ctx.person) {
      h += '<div class="me">' + avatar(first(personName(ctx.person))) + esc(personName(ctx.person)) +
        '<span class="st">you</span></div>';
    }
    h += '<div class="foot"><span>' + (c ? 'Synced across ' + plural(laptops.length, 'laptop', 'laptops') : '') +
      '</span><span>Relate</span></div>';
    h += '<div class="foot inert"><span>Show me around</span></div>';
    h += '<div class="foot inert"><span>Command menu</span><kbd>⌘</kbd><kbd>K</kbd></div>';
    return h;
  }

  // ---- the page ----
  var els = {};
  function build() {
    var root = document.getElementById('root');
    root.innerHTML =
      '<section class="screen"><aside class="sb" id="sb"></aside><div class="main">' +
      '<header class="tb" id="tb"></header><div class="scr" id="scr"></div></div></section>';
    ['sb', 'tb', 'scr'].forEach(function (id) { els[id] = document.getElementById(id); });
    root.addEventListener('click', function (e) {   // every link inside a screen is an element with data-go
      var n = e.target && e.target.closest ? e.target.closest('[data-go]') : null;
      if (n) go(n.getAttribute('data-go'));
    });
  }

  function go(hash) { location.hash = hash; }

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
    var r = resolveRoute();
    var def = screens[r.name];
    var ctx = makeCtx(r);
    if (current.name !== r.name) enter(r.name, ctx);
    setHtml(els.sb, sidebarHtml(ctx, def ? def.nav : ''));
    setHtml(els.tb, def && def.topbar ? guard(r.name + '.topbar', function () { return def.topbar(ctx); }) || '' : '');
    if (!def) return;
    if (!def.built) { setHtml(els.scr, NOT_BUILT); return; }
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
        function () { state.switches = {}; }),   // a failed request switches every screen off
      get('/api/helpers').then(function (h) { state.helpers = h; }, function () {}),
      get('/api/copies').then(function (c) { state.copies = c; state.copiesAt = performance.now(); }, function () {})
    ]).then(function () {
      draw();   // one clock reading for the top bar, the screen and the drawing
      setTimeout(pollSlow, SLOW_EVERY_MS);
    });
  }

  window.App = {
    screen: screen, screenDef: screenDef, watch: watch, get: get, post: post, signDraft: signDraft, signWords: signWords, inDesktop: inDesktop, BROWSER_GITHUB: BROWSER_GITHUB, go: go, redraw: redraw, switchOn: switchOn,
    util: {
      esc: esc, ico: ico, ICON: ICON, setHtml: setHtml, clockTime: clockTime, dur: dur, plural: plural,
      cutShort: cutShort, first: first, personName: personName, programName: programName, isMine: isMine,
      ownerOf: ownerOf, helperLetter: helperLetter, avatar: avatar, pill: pill, versionNumber: versionNumber,
      topRight: topRight, flagWords: flagWords
    }
  };

  // The screens register themselves as their scripts load (after this one); the first draw waits for them.
  function start() {
    build();
    window.addEventListener('hashchange', draw);
    draw();
    pollChanges();
    pollSlow();
    setInterval(draw, 1000);   // the helpers' seconds keep time with the top bar
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else setTimeout(start, 0);
})();
