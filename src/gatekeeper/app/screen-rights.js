// The Rights screen (#/rights): the team's rights, the 14 lines of what only a person decides, each with a three-way
// switch (person, draft, ai), and the 4 classes of action read-only below them (docs/rights.md, "The Rights screen").
// It reads GET /api/rights and shows each line's words exactly as the record gives them. A press on another value
// makes the draft through POST /api/rights/drafts and confirms it with App.signDraft (a passkey or GitHub, as every
// other signing); until it is confirmed the switch shows the value in force. A line the copy's floor holds to a
// person (`fixed`) shows person and cannot be changed. Every text from the server is set through esc, never as markup.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  var EVERY_MS = 5000;   // the rights are read again this often while the screen is shown
  // stand-in words (picks page)
  var W = {
    starter: 'These are the starting rules. No one has confirmed them yet.',
    signed: 'A confirmed record is in force.',
    signedBy: 'A confirmed record is in force, confirmed by ',
    classes: 'Actions',
    person: 'Person',
    draft: 'Draft',
    ai: 'AI',
    group: 'Who decides: ',
    fixed: 'Only a person can hold this line.',
    saving: 'Confirming…',
    unreadable: 'The rules could not be read just now.',
    unreached: 'The server could not be reached.',
    notYours: 'Not confirmed: the server’s draft is not what you asked for.',
    classWho: { person: 'Person', draft: 'Draft', ai: 'AI' }
  };
  // stand-in words (picks page): with the switch tabs_seven on AI helpers are called agents (as screen-product.js's AIH)
  function names() { return App.switchOn && App.switchOn('tabs_seven') ? ['agents', 'agent'] : ['AI helpers', 'AI helper']; }
  function heading() { return 'What ' + names()[0] + ' may do'; }
  function lead() {
    var n = names()[1];
    return 'These are the rules your team\u2019s ' + names()[0] + ' follow. On each line, pick who decides: a person, ' +
      (n === 'agent' ? 'an agent' : 'an AI helper') + ' with a person\u2019s yes, or the ' + n + ' alone.';
  }
  var CHOICES = ['person', 'draft', 'ai'];

  var S = null;   // the shown screen's state; null when it is not shown

  function fresh() { return { ans: null, loaded: false, bad: false, busy: {}, foot: {}, focus: null }; }

  function reason(r) {
    var b = r && r.body;
    return b && b.reason ? String(b.reason) : 'The server answered ' + (r ? r.status : 'nothing') + '.';
  }

  function read(mounted) {
    return App.get('/api/rights').then(function (a) {
      if (S !== mounted) return;
      mounted.ans = a; mounted.loaded = true; mounted.bad = false;
      App.redraw();
    }, function () {
      if (S === mounted && !mounted.loaded) { mounted.bad = true; App.redraw(); }   // later failures keep the last good answer
    });
  }
  function poll(mounted) {
    read(mounted).then(function () {
      if (S === mounted) setTimeout(function () { poll(mounted); }, EVERY_MS);
    });
  }

  // ---- drawing ----
  function sourceLine(a) {
    if (a.source !== 'signed') return W.starter;
    return a.signed_by ? W.signedBy + a.signed_by + '.' : W.signed;
  }
  function seg(line) {
    var busy = !!S.busy[line.key];
    var h = '<div class="rt-seg" role="group" aria-label="' + esc(W.group + line.key) + '">';
    CHOICES.forEach(function (who) {
      var on = line.who === who, off = line.fixed || busy;
      h += '<button type="button" class="rt-b' + (on ? ' on' : '') + '" aria-pressed="' + (on ? 'true' : 'false') + '"' +
        (off ? ' disabled' : '') + ' data-rt="set" data-line="' + esc(line.key) + '" data-who="' + who + '">' + esc(W[who]) + '</button>';
    });
    return h + '</div>';
  }
  function row(line) {
    var foot = S.busy[line.key] ? W.saving : S.foot[line.key];
    return '<li class="rt-row" data-key="' + esc(line.key) + '"><div class="rt-words">' + esc(line.words) + '</div>' +
      '<div class="rt-ctl">' + seg(line) +
      (line.fixed ? '<div class="rt-note s12 t3">' + esc(W.fixed) + '</div>' : '') +
      (foot ? '<div class="rt-foot s12' + (S.busy[line.key] ? ' t3' : ' red') + '" role="status">' + esc(foot) + '</div>' : '') +
      '</div></li>';
  }
  function body() {   // the lead, the record's line, the 14 lines and the classes: the Rights screen and the Settings section draw the same
    var a = S.ans;
    var h = '<div class="rt-lead t2">' + esc(lead()) + '</div>' +
      '<div class="rt-src s12 t3">' + esc(sourceLine(a)) + '</div><ul class="rt-lines">';
    (a.lines || []).forEach(function (l) { h += row(l); });
    h += '</ul><h2 class="rt-h2">' + esc(W.classes) + '</h2><ul class="rt-classes">';
    (a.classes || []).forEach(function (c) {
      h += '<li class="rt-class" data-class="' + esc(c.key) + '"><span class="rt-ckey">' + esc(c.key) + '</span>' +
        '<span class="rt-cwho t2">' + esc(W.classWho[c.who] || c.who) + '</span></li>';
    });
    return h + '</ul>';
  }
  function html() {
    if (!S.loaded) return S.bad ? '<div class="rt-wrap"><div class="rt-main"><div class="note">' + esc(W.unreadable) + '</div></div></div>' : '';
    return '<div class="rt-wrap"><div class="rt-main"><h1 class="rt-h1">' + esc(heading()) + '</h1>' + body() + '</div></div>';
  }
  function sectionHtml() {   // inside Settings: no heading (Settings draws its own), nothing until the rights are read
    if (!S.loaded) return S.bad ? '<div class="note">' + esc(W.unreadable) + '</div>' : '';
    return '<div class="rt-in">' + body() + '</div>';
  }
  function keepFocus(el) {   // the press's button is focused again when its row is drawn again
    if (S.focus && !S.busy[S.focus[0]] && el.querySelector) {
      var b = el.querySelector('[data-line="' + S.focus[0] + '"][data-who="' + S.focus[1] + '"]');
      S.focus = null;
      if (b && !b.disabled && b.focus) b.focus();
    }
  }

  // ---- a press: the draft, then the signing ----
  function lineOf(key) {
    var ls = (S && S.ans && S.ans.lines) || [];
    for (var i = 0; i < ls.length; i++) if (ls[i].key === key) return ls[i];
    return null;
  }
  function asked(statement, key, who) {   // the draft the server made is the one asked for
    var s = null, i;
    try { s = JSON.parse(statement); } catch (e) { return false; }
    if (!s || s.what !== 'rights' || !Array.isArray(s.lines)) return false;
    for (i = 0; i < s.lines.length; i++) {
      var f = String(s.lines[i]).split('|');
      if (f[0] === key) return f[1] === who;
    }
    return false;
  }
  function choose(key, who) {
    var line = lineOf(key);
    if (!S || !line || line.fixed || line.who === who || S.busy[key]) return;
    var mounted = S;
    S.busy[key] = true; S.foot[key] = null; S.focus = [key, who];   // the press's button is focused again when the row is drawn again
    App.redraw();
    function fail(t) { mounted.foot[key] = t; }
    App.post('/api/rights/drafts', { line: key, who: who }).then(function (r) {
      if (!(r.status === 201 && r.body && r.body.id && typeof r.body.statement === 'string')) { fail(reason(r)); return null; }
      if (!asked(r.body.statement, key, who)) { fail(W.notYours); return null; }
      return App.signDraft(r.body.id, r.body.statement).then(function (res) {
        if (res.ok) return read(mounted);
        if (res.passkey) fail(App.signWords().none); else fail(res.reason);
      });
    }, function () { fail(W.unreached); }).then(function () {
      delete mounted.busy[key];
      if (S === mounted) App.redraw();
    });
  }
  function onClick(e) {
    if (!S) return;
    var n = e.target && e.target.closest ? e.target.closest('[data-rt]') : null;
    if (!n || n.hasAttribute('disabled')) return;
    choose(n.getAttribute('data-line'), n.getAttribute('data-who'));
  }

  var listeners = null;
  function start() {
    S = fresh();
    listeners = [['click', onClick]];
    listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
    poll(S);
  }
  function stop() {
    (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
    listeners = null;
    S = null;
  }
  // Rights as a section of the Settings screen (screen-settings.js): the same reading, switches and signing, drawn into
  // a host element the page gives; Settings calls mount and unmount with its own and draw (the html) on each of its draws.
  App.rightsSection = {
    heading: heading,
    mount: start,
    html: function () { return S ? sectionHtml() : ''; },
    after: function (el) { if (S) keepFocus(el); },
    unmount: stop
  };
  var def = {
    built: true, nav: 'rights',
    topbar: function () { return '<div class="crumb"><span>' + esc(heading()) + '</span></div><span class="grow"></span>'; },
    mount: function (el) { start(); },
    draw: function (el) {
      if (!S) return;
      U.setHtml(el, html());
      keepFocus(el);
    },
    unmount: stop,
    // the plain functions, so tests can call them
    state: function () { return S; },
    choose: choose
  };
  App.screen('rights', def);
})();
