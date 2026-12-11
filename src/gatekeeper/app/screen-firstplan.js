// The first plan shown after setup (switch `app_setup`, #/first-plan; docs/first-plan.md). app.js draws it on that address
// once window.FirstPlan exists. It reads GET /api/first-plan (the project's name and sentence, its kind, the team, the event's
// lines, whether an assistant is connected), asks Talk to draft the first plan from those words (POST /api/talk, read back
// with GET /api/talk/<id>) and opens the draft in Talk (#/talk/change/plan/<id>), where a person reads it and confirms it as the
// first version. With no assistant it says so in one line and offers an empty change in Talk. The team's names sit under it with an
// "Invite" button each, shown only where window.relateDesktop.invite exists (the desktop app). Once a first version exists the
// address goes to Talk, or to Product when Talk is off. Every line from the server is set as text, never as markup.
// A classic script; it registers window.FirstPlan, which app.js's `first-plan` screen calls.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  var POLL_MS = 1000;

  // stand-in words (picks page): every line a person reads on this screen
  var W = {
    lead: 'Your first plan',
    drafting: 'Drafting a first plan from your sentence…',
    drafting2: 'It opens as soon as it is ready. You read it, change what is wrong and confirm it as the first version.',
    ready: 'The first plan is ready. Opening it…',
    noAssistant: 'No assistant is connected, so the plan is not drafted. Write the parts yourself.',
    talkOff: 'Drafting is switched off here. Write the parts yourself.',
    failed: 'The plan could not be drafted. Write the parts yourself.',
    reach: 'The server could not be reached.',
    write: 'Write the plan',
    team: 'Your team',
    invite: 'Invite ',
    inviting: 'Inviting ',
    invited: 'Invited ',
    sendLine: 'Send this line to ',
    notInvited: 'Could not invite '
  };
  var KINDS = { website: 'A website', cli: 'A command-line tool', phone: 'A phone app' };   // stand-in words (picks page)

  var S = null;   // { info, phase, line, id, invites: { github: { busy, done, err } } } of the shown screen
  var made = null;   // { asked, id }: the draft this page load made, so coming back to this address opens it again

  function enc(x) { return encodeURIComponent(x); }
  function here() { return location.hash === '#/first-plan'; }
  function next() { App.go(App.switchOn('talk') ? '#/talk' : '#/product'); }
  function line(text) { return String(text == null ? '' : text); }
  function alive(mine) { if (S !== mine) return false; if (!here()) { S = null; return false; } return true; }

  function start(el) {
    var mine = S = { info: null, phase: 'loading', line: '', id: '', invites: {} };
    Promise.all([App.get('/api/first-plan'), App.get('/api/changes')]).then(function (a) {
      if (!alive(mine)) return;
      if (a[1] && Array.isArray(a[1].changes) && a[1].changes.length) { next(); return; }   // a first version exists
      mine.info = a[0];
      afterInfo(mine);
    }, function () {
      if (!alive(mine)) return;
      next();   // not found (no walk made this project) or no answer: this address has nothing to show
    });
  }

  function afterInfo(mine) {
    var info = mine.info;
    if (!info.assistant) { mine.phase = 'hand'; mine.line = W.noAssistant; App.redraw(); return; }
    if (made && made.asked === info.asked) { open(mine, made.id); return; }
    mine.phase = 'drafting';
    App.redraw();
    App.get('/api/suggestions').then(function (j) {   // a draft of these words made before this page was loaded
      var first = String(info.asked).split('\n')[0].slice(0, 200), list = (j && j.suggestions) || [];
      var old = list.filter(function (s) { return s.status === 'ready' && !s.version && s.first_line === first; })[0];
      if (old) return old.id;
      return null;
    }, function () { return null; }).then(function (id) {
      if (!alive(mine)) return;
      if (id) { open(mine, id); return; }
      ask(mine);
    });
  }

  function ask(mine) {
    App.post('/api/talk', { asked: mine.info.asked }).then(function (r) {
      if (!alive(mine)) return;
      if (r.status === 202 && r.body && r.body.id) { poll(mine, r.body.id); return; }
      if (r.status === 404) return hand(mine, W.talkOff);
      hand(mine, r.body && r.body.reason ? line(r.body.reason) : W.failed);
    }, function () { if (alive(mine)) hand(mine, W.reach); });
  }

  function poll(mine, turn) {
    App.get('/api/talk/' + enc(turn)).then(function (t) {
      if (!alive(mine)) return;
      if (t && t.status === 'writing') { setTimeout(function () { if (alive(mine)) poll(mine, turn); }, POLL_MS); return; }
      if (t && t.status === 'ready' && t.draft && t.draft.id && t.draft.first === true) { made = { asked: mine.info.asked, id: t.draft.id }; open(mine, t.draft.id); return; }
      hand(mine, t && t.status === 'failed' && t.reason ? line(t.reason) : t && t.draft_problem ? line(t.draft_problem) : W.failed);
    }, function () { if (alive(mine)) hand(mine, W.reach); });
  }

  function hand(mine, text) { mine.phase = 'hand'; mine.line = text; App.redraw(); }
  function open(mine, id) { mine.phase = 'open'; mine.id = id; App.redraw(); App.go('#/talk/change/plan/' + enc(id)); }

  function invite(github) {
    var mine = S, p = mine && mine.info && mine.info.team.filter(function (m) { return m.github === github; })[0];
    var d = window.relateDesktop;
    if (!p || !d || typeof d.invite !== 'function') return;
    var st = mine.invites[github] = mine.invites[github] || {};
    if (st.busy || st.done) return;
    st.busy = true; st.err = '';
    App.redraw();
    // What the desktop app answers (desktop/inviterun.js `make`): { ok: true, state } once the invite is made (state.line is the join
    // line to send, state.installLine the install line or null), or { ok: false, reason } and nothing was made. Anything else is a failure.
    var done = function (r) {
      if (S !== mine) return;
      st.busy = false;
      if (r && r.ok === true) { st.done = true; st.line = r.state && typeof r.state.line === 'string' ? r.state.line : ''; }
      else st.err = line(r && typeof r.reason === 'string' && r.reason ? r.reason : W.notInvited + p.person + '.');
      App.redraw();
    };
    try {
      Promise.resolve(d.invite({ github: p.github, person: personName(p.person) })).then(done, function () { done(null); });
    } catch (e) { done(null); }
  }

  // The team page's names are as the person typed them ("Emma Example"); an invite takes the team name start.py takes: lowercase
  // letters, digits and hyphens, a letter first, at most 23 characters, never "owner".
  function personName(text) {
    var p = line(text).toLowerCase().replace(/[^a-z0-9-]/g, '-').replace(/-+/g, '-');
    if (!/^[a-z]/.test(p)) p = 'p-' + p;
    p = p.slice(0, 23).replace(/-+$/, '');
    return p === 'owner' || p === '' ? 'owner-1' : p;
  }

  function teamHtml() {
    var info = S.info, can = !!(window.relateDesktop && typeof window.relateDesktop.invite === 'function');
    if (!info || !info.team.length) return '';
    var h = '<div class="fp-team"><div class="hd nw-quiet">' + esc(W.team) + '<span class="n">' + info.team.length + '</span></div>';
    info.team.forEach(function (m) {
      var st = S.invites[m.github] || {}, state = '';
      if (st.done) state = '<span class="fp-ok">' + esc(W.invited + m.person + '.') + '</span>';
      else if (st.err) state = '<span class="fp-err">' + esc(st.err) + '</span>';
      var btn = can && !st.done ? '<button type="button" class="btn sm' + (st.busy ? ' off' : '') + '"' + (st.busy ? ' aria-disabled="true"' : '') +
        ' data-fp="invite" data-github="' + esc(m.github) + '">' + esc((st.busy ? W.inviting : W.invite) + m.person) + '</button>' : '';
      h += '<div class="fp-row"><span class="fp-who">' + esc(m.person) + '</span><span class="t3">' + esc(m.github) + '</span><span class="grow"></span>' + state + btn + '</div>';
      if (st.done && st.line) h += '<div class="fp-row"><span class="note t3">' + esc(W.sendLine + m.person + ':') + '</span></div><div class="fp-row"><code>' + esc(st.line) + '</code></div>';
    });
    return h + '</div>';
  }

  function html() {
    if (!S || !S.info) return '<div class="fp"><div class="fp-col"><div class="note">' + esc(S && S.phase === 'loading' ? '…' : '') + '</div></div></div>';
    var info = S.info, status = '';
    if (S.phase === 'drafting') status = '<div class="fp-status"><div class="note">' + esc(W.drafting) + '</div><div class="note t3">' + esc(W.drafting2) + '</div></div>';
    else if (S.phase === 'open') status = '<div class="fp-status"><div class="note">' + esc(W.ready) + '</div></div>';
    else if (S.phase === 'hand') status = '<div class="fp-status"><div class="note fp-warn">' + esc(S.line) + '</div><div class="acts"><button type="button" class="btn pri" data-fp="hand">' + esc(W.write) + '</button></div></div>';
    return '<div class="fp"><div class="fp-col"><div class="fp-lead t3">' + esc(W.lead) + '</div><h1 class="fp-name">' + esc(info.name) + '</h1>' +
      '<div class="fp-sentence">' + esc(info.sentence) + '</div><div class="fp-kind t2">' + esc(KINDS[info.kind] || '') + '</div>' + status + teamHtml() + '</div></div>';
  }

  function onClick(e) {
    var t = e.target && e.target.closest ? e.target.closest('[data-fp]') : null;
    if (!t || !S) return;
    var what = t.getAttribute('data-fp');
    if (what === 'invite') invite(t.getAttribute('data-github'));
    else if (what === 'hand') App.go(App.switchOn('talk') ? '#/talk/change' : '#/new');   // with Talk off the old screen stays the place to write
  }

  window.FirstPlan = {
    draw: function (el, ctx) {
      if (!here()) return;
      if (ctx && ctx.ver) { S = null; next(); return; }   // the first version is signed: on to Talk
      if (!el._fp) { el._fp = true; el.addEventListener('click', onClick); }
      if (!S) start(el);
      U.setHtml(el, html());
    },
    state: function () { return S; },   // for tests
    reset: function () { S = null; made = null; }   // for tests
  };
})();
