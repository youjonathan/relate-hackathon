// "Invite a teammate" (the switch `invite`): the control under the Laptops list in the side bar (docs/app-screens.md).
// app.js calls `Invite.sidebar(state)` right after the Laptops rows, only while the switch is on, and puts what it answers
// into the side bar's HTML. This file keeps its own state, reads `GET /api/invite` itself (on the first draw, then every
// 4 seconds only while the panel is open) and asks the frame to draw again with `App.redraw`. It writes only `POST /api/invite`
// (the line to send). It never signs, confirms, stores a key or asks for a passphrase: the key-id yes and the passphrase
// stay in Terminal, and the page only shows the command that finishes an invite there. Every text from the server is set as text.
// In the desktop app with the switch `app_setup` on (`window.relateDesktop.invite` exists) the panel makes the invite through the
// app, shows the code and the line to send, then "Waiting for <person> to join…" and "<person> joined": the app confirms the
// joiner on its own sheet (desktop/inviterun.js). The page asks and reads; it never sees a key or a passphrase.
(function () {
  var WORDS = {
    open: 'Invite a teammate',
    close: 'Close',
    nameLabel: 'Name',
    namePlaceholder: 'Their name',
    githubLabel: 'GitHub login',
    githubPlaceholder: 'Their login',
    make: 'Make invite',
    making: 'Making invite…',
    lineHead: 'Send this line to your teammate',
    copy: 'Copy',
    copied: 'Copied',
    listHead: 'Invites',
    waiting: 'Waiting',
    waitingNote: 'They haven’t run the line yet. You can send it again.',
    asked: 'Asked to join',
    askedKeyId: 'Their key ID. Compare it with theirs by voice or video.',
    askedFinish: 'If it matches, finish in Terminal:',
    admitted: 'Admitted',
    admittedNote: 'On the team.',
    notReached: 'Couldn’t reach the server. Try again.',
    notMade: 'Couldn’t make the invite.',
    // stand-in words (picks page): the app's way
    needBoth: 'Give their name and their GitHub login.',
    appLineHead: 'Send this line to your teammate',
    appInstallLead: 'Or this one line, which also installs the app on their Mac',
    appWaiting: function (p) { return 'Waiting for ' + p + ' to join…'; },
    appStop: 'Stop waiting',
    appAsking: function (p) { return p + ' is asking to join. Check the window that opened.'; },
    appSigning: 'Confirming…',
    appJoined: function (p) { return p + ' joined'; },
    appStopped: 'Stopped. Make the invite again to carry on.',
    appFailed: 'The invite stopped.',
    appTerminal: 'Finish in Terminal:'
  };
  var EVERY_MS = 4000, COPIED_MS = 2000, APP_EVERY_MS = 1500;
  var APP_FINAL = { joined: 1, refused: 1, failed: 1, 'needs-terminal': 1, cancelled: 1 };

  var S = {
    open: false, loaded: false, fetching: false, timer: null, data: null, failed: false,
    name: '', github: '', busy: false, foot: null, made: null, copied: {}, focus: null, wired: false,
    sw: false, app: null, appTimer: null
  };

  // ---- the app's way: the desktop app makes the invite and confirms the joiner ----
  function inApp() { return S.sw === true && typeof window !== 'undefined' && !!window.relateDesktop && typeof window.relateDesktop.invite === 'function'; }
  function appRunning() { return !!S.app && S.app.phase && S.app.phase !== 'idle' && !APP_FINAL[S.app.phase]; }
  function appPoll() {
    if (S.appTimer || !window.relateDesktop || !window.relateDesktop.inviteState) return;
    S.appTimer = setTimeout(function () {
      S.appTimer = null;
      window.relateDesktop.inviteState().then(function (a) {
        if (a && typeof a === 'object') S.app = a;
        redraw();
        if (appRunning()) appPoll();
      }, function () { appPoll(); });
    }, APP_EVERY_MS);
  }
  function makeInApp(name, github) {
    if (!name || !github) { S.foot = WORDS.needBoth; redraw(); return; }
    S.busy = true; S.foot = null; redraw();
    window.relateDesktop.invite({ github: github, person: name }).then(function (r) {
      if (r && r.ok === true && r.state && typeof r.state === 'object') {
        S.app = r.state; S.name = ''; S.github = ''; S.foot = null; S.copied = {}; appPoll();
      } else S.foot = (r && r.reason) ? String(r.reason) : WORDS.notMade;
    }, function () { S.foot = WORDS.notMade; }).then(function () { S.busy = false; redraw(); });
  }
  function appStop() {
    if (!window.relateDesktop || !window.relateDesktop.inviteCancel) return;
    window.relateDesktop.inviteCancel().then(function (a) { if (a && typeof a === 'object') S.app = a; redraw(); }, function () { redraw(); });
  }

  function esc(t) {
    return String(t == null ? '' : t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function redraw() { if (window.App && window.App.redraw) window.App.redraw(); }

  // The key id in groups of four, as Terminal shows it (join.group4).
  function group4(keyId) {
    var k = String(keyId == null ? '' : keyId), out = [];
    for (var i = 0; i < k.length; i += 4) out.push(k.slice(i, i + 4));
    return out.join(' ');
  }

  // ---- reading ----
  function read() {
    if (S.fetching || !window.App || !window.App.get) return;
    S.fetching = true;
    window.App.get('/api/invite').then(function (a) {
      S.data = a && typeof a === 'object' ? a : null; S.failed = !S.data; S.loaded = true;
    }, function () { S.failed = true; S.loaded = true; }).then(function () {
      S.fetching = false;
      schedule();
      redraw();
    });
  }
  function schedule() {   // the next read, only while the panel is open
    if (S.timer || !S.open) return;
    S.timer = setTimeout(function () { S.timer = null; if (S.open) read(); }, EVERY_MS);
  }

  // ---- writing: the line to send ----
  function make() {
    if (S.busy) return;
    var name = S.name.replace(/^\s+|\s+$/g, ''), github = S.github.replace(/^\s+|\s+$/g, '').replace(/^@/, '');
    if (inApp()) return makeInApp(name, github);
    var body = { name: name };
    if (github) body.github = github;
    S.busy = true; S.foot = null; redraw();
    window.App.post('/api/invite', body).then(function (r) {
      var b = r && r.body;
      if (r && r.status === 201 && b && b.line) {
        S.made = { name: b.name || name, line: b.line }; S.name = ''; S.github = ''; S.foot = null; S.copied = {};
        S.fetching = false; read();
      } else S.foot = (b && b.reason) ? String(b.reason) : WORDS.notMade;
    }, function () { S.foot = WORDS.notReached; }).then(function () { S.busy = false; redraw(); });
  }

  // ---- copying: the clipboard, else the text selected to copy by hand ----
  function lineOf(key) {
    if (key === 'made') return S.made ? S.made.line : '';
    if (key === 'app-line') return S.app ? String(S.app.line || '') : '';
    if (key === 'app-install') return S.app ? String(S.app.installLine || '') : '';
    if (key === 'app-terminal') return S.app ? String(S.app.terminalLine || '') : '';
    var m = /^(line|admit):(.*)$/.exec(key), inv = (S.data && S.data.invites) || [];
    for (var i = 0; i < inv.length; i++) if (m && inv[i].name === m[2]) return String(inv[i][m[1]] || '');
    return '';
  }
  function copied(key) {
    S.copied[key] = true; redraw();
    setTimeout(function () { delete S.copied[key]; redraw(); }, COPIED_MS);
  }
  function select(key) {
    try {
      var el = document.querySelector('[data-iv-sel="' + key.replace(/(["\\])/g, '\\$1') + '"]');
      var sel = window.getSelection && window.getSelection();
      if (el && sel && document.createRange) { var r = document.createRange(); r.selectNodeContents(el); sel.removeAllRanges(); sel.addRange(r); }
    } catch (err) { /* the text stays on the page to copy by hand */ }
  }
  function copy(key) {
    var text = lineOf(key);
    if (!text) return;
    try {
      var cb = typeof navigator !== 'undefined' && navigator.clipboard;
      if (cb && cb.writeText) cb.writeText(text).then(function () { copied(key); }, function () { select(key); });
      else select(key);
    } catch (err) { select(key); }
  }

  // ---- events (one set on the document; the side bar's HTML is replaced on a redraw) ----
  function attr(n, name) { return n && n.getAttribute ? n.getAttribute(name) : null; }
  function hit(n, name) {
    for (var d = 0; n && d < 6; d++, n = n.parentNode) { var v = attr(n, name); if (v != null) return { node: n, value: v }; }
    return null;
  }
  function onClick(e) {
    var h = hit(e.target, 'data-iv');
    if (!h) return;
    if (h.value === 'toggle') {
      S.open = !S.open;
      if (S.open) { read(); schedule(); }
      redraw();
    } else if (h.value === 'make') make();
    else if (h.value === 'stop') appStop();
    else if (h.value === 'copy') copy(attr(h.node, 'data-iv-key') || '');
  }
  function onInput(e) {
    var t = e.target, f = attr(t, 'data-iv-f');
    if (f !== 'name' && f !== 'github') return;
    S[f] = String(t.value == null ? '' : t.value);   // no redraw: the box keeps what is typed and its place
    S.focus = f;
  }
  function onKey(e) {
    var f = attr(e.target, 'data-iv-f');
    if (e.key === 'Enter' && (f === 'name' || f === 'github')) { if (e.preventDefault) e.preventDefault(); make(); }
  }
  function onFocus(e) { var f = attr(e.target, 'data-iv-f'); S.focus = f === 'name' || f === 'github' ? f : null; }
  function wire() {
    if (S.wired || typeof document === 'undefined' || !document.addEventListener) return;
    S.wired = true;
    document.addEventListener('click', onClick);
    document.addEventListener('input', onInput);
    document.addEventListener('keydown', onKey);
    document.addEventListener('focusin', onFocus);
  }
  function keepFocus() {   // a redraw replaces the boxes: the one being typed in gets its place back
    if (!S.focus || typeof setTimeout === 'undefined') return;
    var f = S.focus;
    setTimeout(function () {
      try {
        var n = document.querySelector('[data-iv-f="' + f + '"]');
        if (n && document.activeElement !== n) { n.focus(); if (n.setSelectionRange) n.setSelectionRange(n.value.length, n.value.length); }
      } catch (err) { /* nothing to restore */ }
    }, 0);
  }

  // ---- drawing ----
  function copyBtn(key) {
    var done = S.copied[key] === true;
    return '<button type="button" class="iv-copy' + (done ? ' iv-done' : '') + '" data-iv="copy" data-iv-key="' + esc(key) + '">' +
      esc(done ? WORDS.copied : WORDS.copy) + '</button>';
  }
  function lineBox(key, text) {
    return '<div class="iv-linebox"><code class="iv-line" data-iv-sel="' + esc(key) + '">' + esc(text) + '</code>' + copyBtn(key) + '</div>';
  }
  function field(f, label, ph, val) {
    return '<label class="iv-f"><span>' + esc(label) + '</span><input class="iv-in" type="text" data-iv-f="' + f + '" value="' + esc(val) +
      '" placeholder="' + esc(ph) + '" autocomplete="off" autocapitalize="off" spellcheck="false"></label>';
  }
  function listed(name) {   // once the list shows the invite, its line is drawn there only
    var inv = (S.data && S.data.invites) || [];
    for (var i = 0; i < inv.length; i++) if (inv[i].name === name) return true;
    return false;
  }
  function appBlock() {   // what the app's invite is doing: every text from the app is set as text
    var a = S.app;
    if (!a || !a.phase || a.phase === 'idle') return '';
    var p = String(a.person || ''), ph = a.phase, h = '<div class="iv-made iv-app iv-app-' + esc(ph) + '">';
    if (ph === 'invite' || ph === 'waiting' || ph === 'starting') {
      if (a.line) {
        h += '<div class="iv-cap">' + esc(WORDS.appLineHead) + '</div>' + lineBox('app-line', a.line);
        if (a.installLine) h += '<div class="iv-note">' + esc(WORDS.appInstallLead) + '</div>' + lineBox('app-install', a.installLine);
      }
      h += '<div class="iv-note iv-waiting">' + esc(WORDS.appWaiting(p)) + '</div>' +
        '<button type="button" class="iv-copy" data-iv="stop">' + esc(WORDS.appStop) + '</button>';
    } else if (ph === 'asking') h += '<div class="iv-note">' + esc(WORDS.appAsking(p)) + '</div>';
    else if (ph === 'signing') h += '<div class="iv-note">' + esc(WORDS.appSigning) + '</div>';
    else if (ph === 'joined') h += '<div class="iv-note iv-joined">' + esc(WORDS.appJoined(p)) + '</div>';
    else if (ph === 'needs-terminal') h += '<div class="iv-note">' + esc(WORDS.appTerminal) + '</div>' + lineBox('app-terminal', a.terminalLine || '');
    else if (ph === 'cancelled') h += '<div class="iv-note">' + esc(WORDS.appStopped) + '</div>';
    else h += '<div class="iv-foot" role="alert">' + esc(a.reason || WORDS.appFailed) + '</div>';
    return h + '</div>';
  }
  function form() {
    return '<div class="iv-form">' + field('name', WORDS.nameLabel, WORDS.namePlaceholder, S.name) +
      field('github', WORDS.githubLabel, WORDS.githubPlaceholder, S.github) +
      '<button type="button" class="iv-go" data-iv="make"' + (S.busy || (inApp() && appRunning()) ? ' disabled' : '') + '>' + esc(S.busy ? WORDS.making : WORDS.make) + '</button>' +
      (S.foot ? '<div class="iv-foot" role="alert">' + esc(S.foot) + '</div>' : '') + '</div>' +
      (inApp() ? appBlock() : '') +
      (!inApp() && S.made && !listed(S.made.name) ? '<div class="iv-made"><div class="iv-cap">' + esc(WORDS.lineHead) + '</div>' + lineBox('made', S.made.line) + '</div>' : '');
  }
  function invite(v) {
    var who = v.person && v.name.indexOf(v.person) !== 0 ? v.person : '', st = v.status;
    var h = '<div class="iv-inv iv-' + esc(st) + '"><div class="iv-top"><b class="iv-who">' + esc(v.name) + '</b>' +
      (who ? '<span class="iv-gh">' + esc(who) + '</span>' : '') + (v.github ? '<span class="iv-gh">@' + esc(v.github) + '</span>' : '') +
      '<span class="iv-st"><span class="iv-dot"></span>' + esc(WORDS[st] || st) + '</span></div>';
    if (st === 'waiting') {
      h += '<div class="iv-note">' + esc(WORDS.waitingNote) + '</div>' + lineBox('line:' + v.name, v.line);
    } else if (st === 'asked' && v.problem) {
      h += '<div class="iv-note">' + esc(v.problem) + '</div>';
    } else if (st === 'asked') {
      h += '<div class="iv-note">' + esc(WORDS.askedKeyId) + '</div><div class="iv-keyid">' + esc(group4(v.key_id)) + '</div>' +
        (inApp() ? '' : '<div class="iv-note">' + esc(WORDS.askedFinish) + '</div>' + lineBox('admit:' + v.name, v.admit));   // the app's own block says to check the window that opened
    } else if (st === 'admitted') {
      h += '<div class="iv-note">' + esc(WORDS.admittedNote) + '</div>';
    }
    return h + '</div>';
  }
  function panel() {
    var d = S.data, h = '<div class="iv-panel">' +
      '<button type="button" class="iv-close" data-iv="toggle">' + esc(WORDS.close) + '</button>';
    if (!S.loaded) return h + '</div>';
    if (S.failed && !d) return h + '<div class="iv-foot">' + esc(WORDS.notReached) + '</div></div>';
    if (d && d.can_invite === false) return h + '<div class="iv-why">' + esc(d.why) + '</div></div>';
    h += form();
    var inv = (d && d.invites) || [];
    if (inv.length) h += '<div class="iv-cap iv-list">' + esc(WORDS.listHead) + '</div>' + inv.map(invite).join('');
    return h + '</div>';
  }

  window.Invite = {
    sidebar: function (state) {
      S.sw = !!(state && state.switches && state.switches.app_setup === true);
      wire();
      if (!S.loaded && !S.fetching) read();
      var h = '<div class="iv' + (S.open ? ' iv-open' : '') + '"><button type="button" class="iv-toggle" data-iv="toggle" aria-expanded="' + (S.open ? 'true' : 'false') + '">' +
        '<svg class="ico" width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M7 3v8M3 7h8"/></svg>' +
        '<span>' + esc(WORDS.open) + '</span></button>' + (S.open ? panel() : '') + '</div>';
      if (S.open) keepFocus();
      return h;
    }
  };
})();
