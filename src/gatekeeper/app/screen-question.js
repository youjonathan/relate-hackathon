// The question page (docs/question-screen.md): one open question of the plan with its options side by side, the pick
// panel, and the form that asks a new one. It reads GET /api/questions and writes POST /api/questions/drafts (an ask
// or a pick, confirmed through App.signDraft) and POST /api/questions/<id>/build. Everything is drawn and asked for only
// while the questions switch is on; with it off the frame draws its line for a screen that is not there. Every text from
// the server or typed is set as text. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  var EVERY_MS = 5000;       // the answer is read again this often while the screen is shown
  var TITLE_MAX = 200, OPTIONS_MAX = 12;
  var STATE_WORD = { 'open': 'Open', 'picked': 'Picked', 'set aside': 'Set aside, kept' };
  function T7() { return !!(App.switchOn && App.switchOn('tabs_seven')); }   // with the switch on, AI helpers are called Agents
  function aih(one, many) { return T7() ? (one ? 'agent' : 'agents') : (one ? 'AI helper' : 'AI helpers'); }
  function aihCap(one) { var w = aih(one); return w.charAt(0).toUpperCase() + w.slice(1); }   // at a sentence start: Agents / AI helpers
  function confirmed() { return 'Confirmed. Every ' + aih(true) + ' hears it at its next step.'; }
  var BEST_REASON = 'Our best call: nothing clear came back';

  var S = null;              // the shown screen's state; null when it is not shown
  var listeners = null;

  function on() { return App.switchOn('questions'); }
  function fresh(id, raised) {
    return { id: id, raised: raised || '', ans: null, watch: null, pk: null, said: false, copied: {},
      build: { busy: false, foot: null, records: null },
      ask: { title: '', under: '', opts: ['', ''], sentence: '', sentEd: false, reason: '', busy: false, foot: null, goTo: null, said: false, filled: false } };
  }

  // ---- small helpers ----
  function oneLine(t) { return String(t == null ? '' : t).replace(/[\u0000-\u001f\u007f\u0085\u2028\u2029]+/g, ' '); }
  function questionList() { return (S && S.ans && Array.isArray(S.ans.questions)) ? S.ans.questions : []; }
  function findQuestion(id) {
    var list = questionList();
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].id === id) return list[i];
    return null;
  }
  function noteRoute(id) { return '#/research/' + encodeURIComponent(id); }
  function changeRoute(id) { return '#/change/' + encodeURIComponent(id); }
  function questionRoute(id) { return '#/question/' + encodeURIComponent(id); }
  function link(route, text) { return '<span class="lk qu-go" role="link" tabindex="0" data-go="' + esc(route) + '">' + esc(text) + '</span>'; }
  function cut(t, n) { return U.cutShort ? U.cutShort(String(t || ''), n) : String(t || '').slice(0, n); }
  function refusal(r) {
    var b = r && r.body;
    if (b && (b.reason || b.headline)) return String(b.reason || b.headline);
    return 'The server answered ' + (r ? r.status : 'nothing') + '.';
  }
  function andList(list) {
    if (list.length < 2) return list.join('');
    return list.slice(0, -1).join(', ') + ' and ' + list[list.length - 1];
  }

  // the live parts of the drawn version, by name: [{id, name}]; empty before the graph has answered
  function liveParts(ctx) {
    var g = ctx && ctx.graph;
    if (!g) return [];
    var parts = g.parts || {}, out = [];
    (g.items || []).forEach(function (i) {
      if (parts[i.id] === 'kept' || parts[i.id] === 'new') out.push({ id: i.id, name: String(i.name || i.title || i.id) });
    });
    return out.sort(function (a, b) { return a.name.localeCompare(b.name, undefined, { numeric: true }); });
  }
  function isLive(ctx, id) {
    var l = liveParts(ctx);
    for (var i = 0; i < l.length; i++) if (l[i].id === id) return true;
    return false;
  }
  function isNested(ctx, id) {   // a part with a PART_OF link to another part; the plan's top-level parts have none
    var g = ctx && ctx.graph, parts = (g && g.parts) || {};
    return !!(g && (g.links || []).some(function (l) { return l && l.from === id && l.link === 'PART_OF' && parts[l.to]; }));
  }
  function partSelect(ctx, key, value, topOnly) {
    var h = '<select class="qu-in" data-jf="' + key + '"><option value=""' + (value === '' ? ' selected' : '') + '>the whole product</option>';
    liveParts(ctx).forEach(function (p) {
      if (topOnly && isNested(ctx, p.id)) return;
      h += '<option value="' + esc(p.id) + '"' + (value === p.id ? ' selected' : '') + '>' + esc(p.name) + '</option>';
    });
    return h + '</select>';
  }

  // ---- the pick panel's state, with its defaults worked out each time ----
  function allNotes(q) {   // every note under any option, none twice, in the order the options and the server give them
    var seen = {}, out = [];
    (q.options || []).forEach(function (o) {
      (o.evidence || []).forEach(function (n) {
        if (n && n.note && !seen[n.note]) { seen[n.note] = 1; out.push({ id: String(n.note), title: String(n.title || n.note) }); }
      });
    });
    return out;
  }
  function optionOf(q, id) {
    var l = q.options || [];
    for (var i = 0; i < l.length; i++) if (l[i].id === id) return l[i];
    return null;
  }
  function openPick(q, optId) {
    var o = optionOf(q, optId), notes = {};
    ((o && o.evidence) || []).forEach(function (n) { if (n && n.stance === 'supports') notes[n.note] = true; });
    S.pk = { opt: optId, as: '', asEd: false, under: '', underEd: false, notes: notes, best: false,
      sentence: '', sentEd: false, reason: '', reasonEd: false, busy: false, foot: null };
    S.said = false;
  }
  function ticked(q, pk) { return allNotes(q).filter(function (n) { return pk.notes[n.id]; }); }
  function pickValues(q, pk, ctx) {
    var o = optionOf(q, pk.opt) || { title: '' };
    var t = ticked(q, pk);
    var under = pk.underEd ? pk.under : (q.under && q.under.id && isLive(ctx, q.under.id) && !isNested(ctx, q.under.id) ? q.under.id : '');
    return {
      as: pk.asEd ? pk.as : String(o.title || ''),
      under: under,
      sentence: pk.sentEd ? pk.sentence : String(o.title || '') + ': picked for ' + String(q.title || ''),
      reason: pk.reasonEd ? pk.reason : (pk.best && !t.length ? BEST_REASON : (t.length ? t[0].title : '')),
      notes: t, best: !!pk.best
    };
  }
  function restsOk(v) { return (v.notes.length > 0) !== v.best; }   // exactly one of "notes ticked" and "best call" holds
  function pickReady(v) { return restsOk(v) && oneLine(v.as).trim() !== '' && oneLine(v.sentence).trim() !== '' && oneLine(v.reason).trim() !== ''; }

  // ---- the main column ----
  function headHtml(q) {
    var by = q.asked_by ? U.personName(q.asked_by) : 'Someone', at = q.at ? U.clockTime(q.at) : '';
    var h = '<div class="qu-kicker">Question</div><h1 class="qu-h1">' + esc(q.title) + '</h1>' +
      '<div class="qu-meta t2">' + (q.asked_in ? link(changeRoute(q.asked_in), by + ' asked' + (at ? ' at ' + at : '')) :
        esc(by + ' asked' + (at ? ' at ' + at : ''))) + '</div>';
    if (q.under && q.under.title) h += '<div class="qu-meta t2">About ' + esc(q.under.title) + '</div>';
    if (q.raised_from && q.raised_from.line) {   // asked from a helper's raised clash
      h += '<div class="qu-meta t2 qu-from">Asked from ' + esc(q.raised_from.agent || 'a helper') + '\u2019s line: \u201c' + esc(q.raised_from.line) + '\u201d</div>';
    }
    return h;
  }

  function settledHtml(q) {
    var p = q.pick;
    if (!p) return '';
    var by = p.by ? U.personName(p.by) : 'Someone', at = p.at ? U.clockTime(p.at) : '';
    var h = '<div class="qu-settled"><div class="qu-picked">Picked: ' + esc(p.option_title) +
      (p.became && p.became.title ? ', joined the plan as ' + esc(p.became.title) : '') +
      (p.version ? ' in the change ' + link(changeRoute(p.version), by + ' made' + (at ? ' at ' + at : '')) :
        ' in the change ' + esc(by) + ' made' + (at ? ' at ' + esc(at) : '')) + '</div>';
    if (p.rested === 'evidence' && (p.rested_on || []).length) {
      h += '<div class="qu-det"><span class="t3">Rested on</span><span class="qu-links">' + p.rested_on.map(function (n) {
        return link(noteRoute(n.note), n.title || n.note);
      }).join('') + '</span></div>';
    } else if (p.rested === 'evidence') {
      h += '<div class="qu-det"><span class="t3">Rested on notes this laptop does not hold</span></div>';
    } else if (p.rested === 'best call') {
      h += '<div class="qu-det"><span class="t3">Best call</span><span>nothing clear came back</span></div>';
    }
    var aside = (q.options || []).filter(function (o) { return o.state === 'set aside'; }).map(function (o) { return esc(o.title); });
    if (aside.length) h += '<div class="qu-det"><span class="t3">Set aside and kept</span><span>' + andList(aside) + '</span></div>';
    if ((q.picks || 0) > 1) {
      h += '<div class="qu-det t3">This question was picked ' + esc(q.picks) + ' times on different laptops; the newest pick counts.</div>';
    }
    return h + '</div>';
  }

  function evidenceHtml(o) {
    var list = o.evidence || [];
    if (!list.length) return '<div class="qu-det t3">No notes yet.</div>';
    return '<div class="qu-ev">' + list.map(function (n) {
      var st = String(n.stance || '');
      return '<div class="qu-evl"><span class="qu-stance' + (st === 'contradicts' ? ' qu-contra' : '') + '">' + esc(st) + '</span>' +
        link(noteRoute(n.note), n.title || n.note) + '</div>';
    }).join('') + '</div>';
  }

  function helpersHtml(o) {
    var h = '', list = o.work || [];
    list.forEach(function (w) {
      var bits = [esc(w.agent_name || w.agent || 'A helper')];
      if (w.program) bits.push(esc(U.programName(w.program)));
      if (w.laptop) bits.push(esc(w.laptop));
      var heard = w.heard_pick === true ? 'heard the pick' : w.heard_pick === false ? 'not heard yet' : '';
      h += '<div class="qu-wk"><span class="qu-wn">' + bits.join('<span class="qu-sep">\u00b7</span>') + '</span>' +
        (heard ? '<span class="qu-heard' + (w.heard_pick ? '' : ' qu-notyet') + '">' + heard + '</span>' : '') + '</div>';
    });
    if (!h) h = '<div class="qu-det t3">No helper is building this yet.</div>';
    if (o.branch) {
      h += '<div class="qu-det"><span class="t3">Branch</span><span class="qu-mono">' + esc(o.branch) + '</span></div>';
      if (o.folder) h += '<div class="qu-det"><span class="t3">Folder</span><span class="qu-mono">' + esc(o.folder) + '</span></div>';
    }
    return h;
  }

  function optionHtml(q, o) {
    var st = o.state || 'open', picking = S.pk && S.pk.opt === o.id;
    var h = '<div class="qu-opt qu-s-' + esc(st.replace(' ', '-')) + (picking ? ' qu-picking' : '') + '" data-option="' + esc(o.id) + '">' +
      '<div class="qu-ot">' + esc(o.title) + '</div><div class="qu-os">' + esc(STATE_WORD[st] || st) + '</div>' +
      '<div class="qu-sub">Evidence</div>' + evidenceHtml(o) + '<div class="qu-sub">Helpers</div>' + helpersHtml(o);
    if (q.state === 'open') {
      h += '<div class="qu-oa"><span class="btn' + (picking ? ' pri' : '') + '" role="button" tabindex="0" data-qu="pick-open" data-option="' + esc(o.id) + '">Pick this</span></div>';
    }
    return h + '</div>';
  }

  function questionMain(q) {
    var h = headHtml(q) + settledHtml(q) + '<div class="qu-h2">Options <span class="qu-n">' + (q.options || []).length + '</span></div>';
    if (!(q.options || []).length) return h + '<div class="qu-plain t2">No options yet.</div>';
    return h + '<div class="qu-opts">' + q.options.map(function (o) { return optionHtml(q, o); }).join('') + '</div>';
  }

  // ---- the right column of a question: the build, then the pick panel ----
  function claimLine(o) { return o && typeof o.claim === 'string' ? o.claim : ''; }   // the server builds the line
  function optionTitle(q, id) {   // an option's title by its id; the id when the question has no such option
    var o = optionOf(q, id);
    return o && o.title ? String(o.title) : String(id || '');
  }
  function buildHtml(q) {
    var a = S.ans || {}, b = S.build;
    var h = '<div class="qu-sec"><div class="qu-st">Build each option on its own branch</div>';
    if (a.can_build === true) {
      h += '<div class="qu-plain t2">Starts one ' + aih(true) + ' for each option, each in its own folder on its own branch. Your own folder and branch stay as they are.</div>' +
        '<div class="acts"><span class="btn' + (b.busy ? ' off' : '') + '"' + (b.busy ? ' aria-disabled="true"' : '') + ' role="button" tabindex="0" data-qu="build">' +
        (b.busy ? 'Starting\u2026' : 'Build each option') + '</span></div>';
      if (b.foot) h += '<div class="note qu-foot">' + esc(b.foot) + '</div>';
      if (b.records) {
        h += '<div class="qu-recs">' + b.records.map(function (r) {
          var line = r && typeof r === 'object' ? [optionTitle(q, r.option), r.branch, r.folder].filter(Boolean).join(' \u00b7 ') : String(r);
          return '<div class="qu-rec qu-mono">' + esc(line) + '</div>';
        }).join('') + '</div>';
      }
    } else {
      h += '<div class="qu-plain t2">Start ' + (T7() ? 'an agent' : 'an AI helper') + ' for each option in its own folder on its own branch, and give each the line that records its task.</div>';
      (q.options || []).forEach(function (o) {
        if (o.state !== 'open') return;
        var line = claimLine(o);
        if (!line) return;
        h += '<div class="qu-claim"><div class="qu-cn">' + esc(o.title) + '</div><div class="qu-code">' + esc(line) + '</div>' +
          '<div class="acts"><span class="btn sm" role="button" tabindex="0" data-qu="copy" data-option="' + esc(o.id) + '">' +
          (S.copied[o.id] ? 'Copied' : 'Copy') + '</span></div></div>';
      });
    }
    return h + '</div>';
  }

  function panelHtml(q, ctx) {
    var pk = S.pk, o = pk && optionOf(q, pk.opt);
    if (!o) return '';
    var v = pickValues(q, pk, ctx), notes = allNotes(q), sw = App.signWords();
    var h = '<div class="qu-sec" id="qu-panel"><div class="qu-st">Pick \u201c' + esc(o.title) + '\u201d</div>' +
      '<label class="qu-f"><span class="qu-fl">Joins the plan as</span><input class="qu-in" type="text" maxlength="' + TITLE_MAX + '" data-jf="qu:as" value="' + esc(v.as) + '"></label>' +
      '<label class="qu-f"><span class="qu-fl">under</span>' + partSelect(ctx, 'qu:under', v.under, true) + '</label>' +
      '<div class="qu-f"><span class="qu-fl">What the pick rests on</span>';
    notes.forEach(function (n) {
      h += '<label class="qu-chk"><input type="checkbox" data-qu="tick" data-note="' + esc(n.id) + '"' + (pk.notes[n.id] ? ' checked' : '') + '><span>' + esc(n.title) + '</span></label>';
    });
    if (!notes.length) h += '<div class="qu-plain t3">No notes under any option yet.</div>';
    h += '<label class="qu-chk"><input type="checkbox" data-qu="best" ' + (pk.best ? 'checked' : '') + '><span>Nothing clear came back: our best call</span></label>';
    if (!restsOk(v)) h += '<div class="note">Tick the notes it rests on, or choose our best call, not both and not neither.</div>';
    h += '</div>' +
      '<label class="qu-f"><span class="qu-fl">The sentence</span><input class="qu-in" type="text" data-jf="qu:sentence" value="' + esc(v.sentence) + '"></label>' +
      '<label class="qu-f"><span class="qu-fl">The reason</span><textarea class="qu-in" rows="2" data-jf="qu:reason">' + esc(v.reason) + '</textarea></label>';
    if (pk.busy) h += '<div class="note">' + esc(sw.will) + '\u2026</div>';
    if (pk.foot) h += '<div class="note qu-foot">' + esc(pk.foot) + '</div>';
    var ok = pickReady(v) && !pk.busy;
    h += '<div class="acts qu-act"><span class="btn pri' + (ok ? '' : ' off') + '"' + (ok ? '' : ' aria-disabled="true"') + ' role="button" tabindex="0" data-qu="pick-go">Confirm</span>' +
      '<span class="btn ghost' + (pk.busy ? ' off' : '') + '" role="button" tabindex="0" data-qu="pick-cancel">Cancel</span></div></div>';
    return h;
  }

  function questionSide(q, ctx) {
    var h = '';
    if (q.state === 'open') h += buildHtml(q) + panelHtml(q, ctx);
    if (S.said) h += '<div class="qu-sec qu-said">' + esc(confirmed()) + '</div>';
    return h;
  }

  // ---- asking ----
  // From a raised clash (#/question/new?raised=<id>): the helper's line above the form and the ways it offered as the
  // options. The title stays empty for the person to write. Once the answer holds the raise, the options are filled once.
  function raiseOf(id) {
    var list = S && S.ans && Array.isArray(S.ans.raised) ? S.ans.raised : [];
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].id === id) return list[i];
    return null;
  }
  function raisedFrom() {   // the raise the form asks from, or null (none given, not held yet, or already asked)
    var r = S.raised ? raiseOf(S.raised) : null;
    return r && !r.question ? r : null;
  }
  function fillRaised() {
    var a = S.ask, r = raisedFrom();
    if (!r || a.filled) return;
    a.filled = true;
    var ways = (Array.isArray(r.options) ? r.options : []).filter(function (o) { return typeof o === 'string' && o; }).slice(0, OPTIONS_MAX);
    if (ways.length && !a.opts.some(function (t) { return t !== ''; })) { while (ways.length < 2) ways.push(''); a.opts = ways; }
  }
  function raisedNote() {
    if (!S.raised) return '';
    var r = raiseOf(S.raised);
    if (!r) return S.ans ? '<div class="qu-plain t2 qu-raised">This clash is not on the page any more; the question is asked on its own.</div>' : '';
    if (r.question) {
      return '<div class="qu-plain t2 qu-raised">The team was asked already: ' + link(questionRoute(r.question), 'open the question') + '</div>';
    }
    var a = r.agent || {};
    return '<div class="qu-raised"><div class="qu-kicker">A helper raised a clash</div><div class="qu-raised-line">' +
      esc((a.name || 'A helper') + (a.laptop ? ', on ' + a.laptop + ',' : '') + ' said: \u201c' + (r.line || '') + '\u201d') + '</div></div>';
  }
  function askValues(ctx) {
    var a = S.ask, title = oneLine(a.title).trim();
    var under = a.under && isLive(ctx, a.under) ? a.under : '';
    return { title: title, under: under, sentence: a.sentEd ? a.sentence : 'Open question: ' + title };
  }
  function askMain(ctx) {
    fillRaised();
    var a = S.ask, v = askValues(ctx);
    var h = '<div class="qu-kicker">New question</div><h1 class="qu-h1">Ask the team a question</h1>' + raisedNote() +
      '<div class="qu-plain t2">An open question names the options the team is choosing between. ' + aihCap(false) + ' can build each option on its own branch until a person picks one.</div>' +
      '<label class="qu-f qu-top"><span class="qu-fl">The question</span><input class="qu-in" type="text" maxlength="' + TITLE_MAX + '" data-jf="qu:ask-title" placeholder="Which sign-up flow?" value="' + esc(a.title) + '"></label>' +
      '<label class="qu-f"><span class="qu-fl">About</span>' + partSelect(ctx, 'qu:ask-under', v.under) + '</label>' +
      '<div class="qu-f"><span class="qu-fl">Options</span>';
    a.opts.forEach(function (t, i) {
      h += '<div class="qu-orow"><input class="qu-in" type="text" maxlength="' + TITLE_MAX + '" data-jf="qu:ask-opt-' + i + '" aria-label="Option ' + (i + 1) + '" placeholder="Option ' + (i + 1) + '" value="' + esc(t) + '">' +
        (i >= 2 ? '<span class="btn sm ghost" role="button" tabindex="0" data-qu="del-opt" data-i="' + i + '">Remove</span>' : '') + '</div>';
    });
    if (a.opts.length < OPTIONS_MAX) h += '<div class="acts"><span class="btn sm" role="button" tabindex="0" data-qu="add-opt">Add another option</span></div>';
    return h + '</div>';
  }
  function askSide(ctx) {
    var a = S.ask, v = askValues(ctx), sw = App.signWords();
    var h = '<div class="qu-sec"><div class="qu-st">Confirm the question</div>' +
      '<label class="qu-f"><span class="qu-fl">The sentence</span><input class="qu-in" type="text" data-jf="qu:ask-sentence" value="' + esc(v.sentence) + '"></label>' +
      '<label class="qu-f"><span class="qu-fl">The reason</span><textarea class="qu-in" rows="3" data-jf="qu:ask-reason" placeholder="Why the team has not decided yet">' + esc(a.reason) + '</textarea></label>';
    if (a.busy) h += '<div class="note">' + esc(sw.will) + '\u2026</div>';
    if (a.foot) h += '<div class="note qu-foot">' + esc(a.foot) + '</div>';
    if (a.said) h += '<div class="note">' + esc(confirmed()) + '</div>';
    return h + '<div class="acts qu-act"><span class="btn pri' + (a.busy || a.said ? ' off' : '') + '"' + (a.busy || a.said ? ' aria-disabled="true"' : '') +
      ' role="button" tabindex="0" data-qu="ask-go">Confirm</span></div></div>';
  }

  function html(ctx) {
    if (S.id === 'new') {
      return '<div class="qu-wrap" id="qu-wrap"><div class="qu-main"><div class="qu-inner">' + askMain(ctx) + '</div></div><aside class="qu-side">' + askSide(ctx) + '</aside></div>';
    }
    if (!S.ans) return '<div class="qu-wrap"></div>';
    var q = findQuestion(S.id);
    if (!q) return '<div class="qu-wrap"><div class="qu-main"><div class="qu-inner"><div class="qu-plain t2">No question with this id here.</div></div></div></div>';
    return '<div class="qu-wrap" id="qu-wrap"><div class="qu-main"><div class="qu-inner">' + questionMain(q) + '</div></div><aside class="qu-side">' + questionSide(q, ctx) + '</aside></div>';
  }

  // ---- writing: a draft, then the person's own confirm ----
  function readStatement(r) {
    if (!(r.status === 201 && r.body && r.body.id && typeof r.body.statement === 'string')) return null;
    try { var s = JSON.parse(r.body.statement); return s && typeof s === 'object' ? { id: r.body.id, text: r.body.statement, obj: s } : null; } catch (e) { return null; }
  }
  // posts the draft, checks that the statement holds what was shown, confirms it; calls done(statement) on success
  function writeDraft(st, body, holds, done) {
    var mine = S;
    st.busy = true; st.foot = null;
    App.redraw();
    function fail(t) { st.foot = t; }
    App.post('/api/questions/drafts', body).then(function (r) {
      var s = readStatement(r);
      if (!s) { fail(refusal(r)); return null; }
      if (!holds(s.obj)) { fail('Not confirmed: the server\u2019s draft is not what was shown.'); return null; }
      return App.signDraft(s.id, s.text).then(function (res) {
        if (res.ok) done(s.obj);
        else if (res.passkey) fail(App.signWords().none);
        else fail(res.reason);
      });
    }, function () { fail('The server could not be reached.'); }).then(function () {
      st.busy = false;
      if (S === mine) { refreshNow(); App.redraw(); }
    });
  }
  function listHas(list, prefix) {
    return Array.isArray(list) && list.some(function (x) { return String(x).indexOf(prefix) === 0; });
  }
  function confirmPick(ctx) {
    var q = findQuestion(S.id), pk = S.pk;
    if (!q || !pk || pk.busy) return;
    var v = pickValues(q, pk, ctx);
    if (!pickReady(v)) return;
    var body = { pick: { question: q.id, option: pk.opt, as: oneLine(v.as).trim(), under: v.under,
      rested_on: v.best ? [] : v.notes.map(function (n) { return n.id; }).sort(), best_call: v.best },
      sentence: oneLine(v.sentence).trim(), reason: oneLine(v.reason).trim() };
    writeDraft(pk, body, function (s) { return listHas(s.picks, q.id + '|' + pk.opt + '|'); }, function () {
      S.said = true; S.pk = null;
    });
  }
  function questionIdOf(statement) {   // the id of the question a statement asks: its first `asks` entry's first part
    var e = Array.isArray(statement.asks) && statement.asks.length ? String(statement.asks[0]) : '';
    var at = e.indexOf('|');
    return at > 0 ? e.slice(0, at) : '';
  }
  function askProblem(ctx) {   // one plain line, or null when the form can be posted
    var a = S.ask, title = oneLine(a.title).trim(), seen = {}, opts = [], dup = null;
    if (!title) return 'Write the question first.';
    a.opts.forEach(function (t) {
      var x = oneLine(t).trim();
      if (!x) return;
      var k = x.toLowerCase();
      if (seen[k]) dup = x;
      seen[k] = 1; opts.push(x);
    });
    if (dup) return 'Each option needs its own words; \u201c' + dup + '\u201d is there twice.';
    if (opts.length < 2) return 'Give at least two options.';
    if (!oneLine(askValues(ctx).sentence).trim()) return 'Write the sentence.';
    if (ctx && ctx.ver && !oneLine(a.reason).trim()) return 'Say why the team has not decided yet: the reason is part of the change.';
    return null;
  }
  function confirmAsk(ctx) {
    var a = S.ask;
    if (a.busy || a.said) return;
    var bad = askProblem(ctx);
    if (bad) { a.foot = bad; App.redraw(); return; }
    var v = askValues(ctx), opts = [];
    a.opts.forEach(function (t) { var x = oneLine(t).trim(); if (x) opts.push(x); });
    var body = { ask: { title: v.title, under: v.under, options: opts }, sentence: oneLine(v.sentence).trim(), reason: oneLine(a.reason).trim() };
    if (ctx && ctx.ver && ctx.ver.idea_id) body.idea = ctx.ver.idea_id;
    var from = raisedFrom();
    if (from) body.ask.from_raised = from.id;
    writeDraft(a, body, function (s) { return !!questionIdOf(s); }, function (s) {
      a.said = true; a.goTo = questionIdOf(s);
    });
  }
  function startBuild() {
    var q = findQuestion(S.id), b = S.build;
    if (!q || b.busy || !S.ans || S.ans.can_build !== true) return;
    var mine = S;
    b.busy = true; b.foot = null; b.records = null;
    App.redraw();
    App.post('/api/questions/' + encodeURIComponent(q.id) + '/build', {}).then(function (r) {
      var recs = r.body && (r.body.records || r.body.options);
      if ((r.status === 202 || r.status === 200) && Array.isArray(recs)) b.records = recs;
      else if (r.status === 202 || r.status === 200) b.foot = 'Started.';
      else b.foot = refusal(r);
    }, function () { b.foot = 'The server could not be reached.'; }).then(function () {
      b.busy = false;
      if (S === mine) { refreshNow(); App.redraw(); }
    });
  }

  // ---- reading ----
  function goWhenHeld() {   // after an ask is confirmed, the page opens the new question once the read holds it
    var g = S && S.ask.goTo;
    if (g && findQuestion(g)) { S.ask.goTo = null; App.go(questionRoute(g)); }
  }
  function refreshNow() {
    var mine = S;
    if (!mine || !on()) return;
    App.get('/api/questions').then(function (json) {
      if (S !== mine) return;
      S.ans = json; goWhenHeld(); App.redraw();
    }, function () { /* keep the last good answer */ });
  }

  // ---- events ----
  function onClick(e) {
    if (!S) return;
    var n = e.target && e.target.closest ? e.target.closest('[data-qu]') : null;
    if (!n) return;
    var a = n.getAttribute('data-qu'), q = findQuestion(S.id), ctx = lastCtx;
    if (a === 'pick-open') { if (q && q.state === 'open') { openPick(q, n.getAttribute('data-option')); App.redraw(); } }
    else if (a === 'pick-cancel') { if (S.pk && !S.pk.busy) { S.pk = null; App.redraw(); } }
    else if (a === 'tick') { if (S.pk) { var id = n.getAttribute('data-note'); S.pk.notes[id] = !S.pk.notes[id]; S.pk.foot = null; App.redraw(); } }
    else if (a === 'best') { if (S.pk) { S.pk.best = !S.pk.best; S.pk.foot = null; App.redraw(); } }
    else if (a === 'pick-go') confirmPick(ctx);
    else if (a === 'build') startBuild();
    else if (a === 'copy') copyLine(q, n.getAttribute('data-option'));
    else if (a === 'add-opt') { if (S.ask.opts.length < OPTIONS_MAX) { S.ask.opts.push(''); S.ask.foot = null; App.redraw(); } }
    else if (a === 'del-opt') { var i = parseInt(n.getAttribute('data-i'), 10); if (i >= 2 && i < S.ask.opts.length) { S.ask.opts.splice(i, 1); S.ask.foot = null; App.redraw(); } }
    else if (a === 'ask-go') confirmAsk(ctx);
  }
  function copyLine(q, optId) {
    var o = q && optionOf(q, optId);
    if (!o) return;
    var line = claimLine(o);
    if (!line) return;
    try {
      var cb = typeof navigator !== 'undefined' && navigator.clipboard;
      if (cb && cb.writeText) cb.writeText(line).then(function () { if (S) { S.copied[optId] = true; App.redraw(); } }, function () { /* the line stays on the page to copy by hand */ });
      else { S.copied[optId] = true; App.redraw(); }
    } catch (err) { /* the line stays on the page to copy by hand */ }
  }
  function onInput(e) {
    var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-jf') : null;
    if (f == null || !S || f.indexOf('qu:') !== 0) return;
    var v = String(t.value == null ? '' : t.value), pk = S.pk, a = S.ask, m;
    if (f === 'qu:as' && pk) { pk.as = oneLine(v).slice(0, TITLE_MAX); pk.asEd = true; pk.foot = null; }
    else if (f === 'qu:under' && pk) { pk.under = v; pk.underEd = true; pk.foot = null; }
    else if (f === 'qu:sentence' && pk) { pk.sentence = oneLine(v); pk.sentEd = true; pk.foot = null; }
    else if (f === 'qu:reason' && pk) { pk.reason = oneLine(v); pk.reasonEd = true; pk.foot = null; }
    else if (f === 'qu:ask-title') { a.title = oneLine(v).slice(0, TITLE_MAX); a.foot = null; }
    else if (f === 'qu:ask-under') { a.under = v; a.foot = null; }
    else if (f === 'qu:ask-sentence') { a.sentence = oneLine(v); a.sentEd = true; a.foot = null; }
    else if (f === 'qu:ask-reason') { a.reason = oneLine(v); a.foot = null; }
    else if ((m = /^qu:ask-opt-(\d+)$/.exec(f)) && +m[1] < a.opts.length) { a.opts[+m[1]] = oneLine(v).slice(0, TITLE_MAX); a.foot = null; }
    else return;
    App.redraw();
  }

  // ---- the screen ----
  var lastCtx = null;
  function teardown() {
    (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
    listeners = null;
    if (S && S.watch) S.watch.stop();
    S = null;
  }
  function routeParts(ctx) {   // the address's first part and the ?raised=<id> after it: "new?raised=ID" is the form from a raise
    var p = ctx && ctx.params && ctx.params[0] ? String(ctx.params[0]) : '', at = p.indexOf('?'), q = at < 0 ? '' : p.slice(at + 1);
    var m = /(?:^|&)raised=([^&]*)/.exec(q), raised = '';
    if (m) { try { raised = decodeURIComponent(m[1]); } catch (e) { raised = ''; } }
    return { id: at < 0 ? p : p.slice(0, at), raised: p.slice(0, at < 0 ? p.length : at) === 'new' ? raised : '' };
  }
  function routeId(ctx) { return routeParts(ctx).id; }
  // keeps the state in step with the switch and the address: nothing is read or drawn while the switch is off
  function ensure(ctx) {
    lastCtx = ctx;
    if (!on()) { if (S) teardown(); return false; }
    var id = routeId(ctx), raised = routeParts(ctx).raised;
    if (S && (S.id !== id || S.raised !== raised)) teardown();
    if (!S) {
      S = fresh(id, raised);
      var mine = S;
      S.watch = App.watch('/api/questions', EVERY_MS, function (json) {
        if (S !== mine) return;
        if (!on()) { teardown(); return; }
        S.ans = json; goWhenHeld();
      });
      S.ans = S.watch.last();
      listeners = [['click', onClick], ['input', onInput], ['change', onInput]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
    }
    return true;
  }

  function crumb(tail) {
    return '<div class="crumb"><span class="qu-go" data-go="#/product">Product</span><span class="sep">\u203a</span><span>Questions</span><span class="sep">\u203a</span><span>' +
      esc(tail) + '</span></div><span class="grow"></span>' + U.topRight('Search');
  }

  var def = {
    nav: 'product',
    unknownWhenOff: true,   // with the switch off, its address opens what an unknown address opens
    topbar: function (ctx) {
      if (!ensure(ctx)) return '';
      if (S.id === 'new') return crumb('Ask a question');
      var q = findQuestion(S.id);
      return crumb(q ? cut(q.title, 40) : 'Question');
    },
    mount: function (el, ctx) { ensure(ctx); },
    draw: function (el, ctx) {
      if (!ensure(ctx)) return;
      var out = html(ctx);
      if (el._html !== out) {
        var cols = ['.qu-main', '.qu-side'], scrolls = cols.map(function (c) { var b = el.querySelector ? el.querySelector(c) : null; return b ? b.scrollTop : 0; });
        App.keepJudgeFocus(el, function () { U.setHtml(el, out); });
        cols.forEach(function (c, i) {   // a redraw keeps each column's scroll position
          var again = el.querySelector ? el.querySelector(c) : null;
          if (again && scrolls[i]) again.scrollTop = scrolls[i];
        });
      }
    },
    unmount: function () { teardown(); },
    // the plain functions, so tests can call them
    state: function () { return S; },
    claimLine: function (o) { return claimLine(o); }
  };
  // The frame treats a screen whose switch is off like one that is not built: it draws its one line and calls nothing else.
  Object.defineProperty(def, 'built', { get: function () { return on(); }, enumerable: true });
  App.screen('question', def);
})();
