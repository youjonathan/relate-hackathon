// The Research screen (docs/app-screens.md): the team's shared research notes, each with where it was read, who added
// it, what it supports, the signed changes that cite it and what to watch for, and (with the research switch on) the
// research crew's panel: start a run, watch it, stop it, and read its report. It reads GET /api/research and writes
// only POST /api/research/crew and /api/research/crew/stop. Every text from the server is set as text, never as markup; an address is a link only when it is http or
// https. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util, pointerMode = U.pointerMode, onPointer = U.onPointer, onAnyKey = U.onAnyKey;
  var esc = U.esc, ico = U.ico, ICON = U.ICON;

  var EVERY_MS = 3000;       // the answer is read again this often while the screen is shown
  var KIND_WORD = { ScoringLine: 'scoring line', Choice: 'part', Version: 'change', Idea: 'idea', Option: 'option' };

  var S = null;              // the shown screen's state; null when it is not shown
  var listeners = null;

  function fresh() {
    return { ans: null, watch: null, seeOpen: false, scrolled: null, jc: null,
      crew: { confirm: false, busy: false, foot: null, edit: {} },
      share: { ask: null, busy: false, foot: {} } };   // a kept note's one confirmation (its id), a share running, a refusal's plain reason by note id   // the crew panel: the one confirmation, a call running, a plain line, rule overrides typed
  }

  // ---- small helpers ----
  function safeLink(address) {   // the address when it is an http or https one with no white space, else null
    var a = String(address == null ? '' : address).trim();
    return /^https?:\/\/[^\s]+$/i.test(a) ? a : null;
  }
  function noteRoute(id) { return '#/research/' + encodeURIComponent(id); }

  function addedBy(n) {
    var a = n.added_by;
    if (!a) return '';
    if (a.kind === 'person') return 'Added by ' + esc(U.personName(a.name)) + '.';
    var h = esc(a.name || a.id || 'a helper');
    if (a.person) h += ', ' + esc(U.personName(a.person)) + '\u2019s helper';
    return 'Added by ' + h + '.';
  }

  function sourceHtml(n) {   // under "Source": the source as a short name and when it was read, who added it, and "Show proof" (full address, fingerprint, page state)
    var bits = [], name = U.sourceName(n.address, n.sha256);
    if (name) bits.push(esc(name));
    if (n.read) bits.push('read on ' + esc(n.read));
    var line = bits.length ? '<div class="rs-src">' + bits.join('<span class="rs-sep">\u00b7</span>') + '</div>' : '';
    var by = addedBy(n);
    return U.foldHtml('src:' + n.id, 'Source', line + U.proofHtml('note:' + n.id, U.noteProofRows(n)) + (by ? '<div class="rs-by s12 t3">' + by + '</div>' : ''));
  }

  var STANCES = [['supports', 'Supports'], ['contradicts', 'Contradicts'], ['concerns', 'About']];
  function shownLinks(n) {   // the note's links; one to an option is left out unless the questions switch is on
    return (n.links || []).filter(function (l) { return l.kind !== 'Option' || App.switchOn('questions'); });
  }
  function linksHtml(n) {   // the note's links, grouped by stance; only the groups that have links
    var list = shownLinks(n), h = '';
    STANCES.forEach(function (g) {
      var mine = list.filter(function (l) { return l.stance === g[0]; });
      if (!mine.length) return;
      h += '<div class="rs-det' + (g[0] === 'contradicts' ? ' rs-contra' : '') + '"><span class="' + (g[0] === 'contradicts' ? 'rs-cword' : 't3') + '">' + g[1] + '</span><span class="rs-chips">';
      mine.forEach(function (s) {
        var word = KIND_WORD[s.kind] || String(s.kind || '');
        var go = s.kind === 'Version' && s.id ? ' data-go="#/change/' + esc(encodeURIComponent(s.id)) + '"' : '';
        h += '<span class="tag rs-chip' + (s.dropped ? ' rs-dropped' : '') + (go ? ' rs-go' : '') + '"' + go + '>' +
          '<span class="rs-kind">' + esc(word) + '</span><span class="rs-cut" title="' + esc(s.name || s.id) + '">' + esc(s.name || s.id) + '</span>' +
          (s.dropped ? '<span class="rs-kind">dropped</span>' : '') + '</span>';
      });
      h += '</span></div>';
    });
    return h || '<div class="rs-det t3">Linked to nothing yet.</div>';
  }

  function citedHtml(n) {
    var list = n.cited_by || [];
    if (!list.length) return '';
    var h = '<div class="rs-det"><span class="t3">Cited by</span><span class="rs-cites">';
    list.forEach(function (c) {
      var when = U.clockTime(c.at);
      h += '<span class="rs-cite"><span class="lk rs-go" data-go="#/change/' + esc(encodeURIComponent(c.version)) + '">' +
        esc(U.personName(c.signer) || 'Someone') + (when ? ' at ' + esc(when) : '') + '</span>' +
        (c.sentence ? '<span class="t2 rs-cut" title="' + esc(c.sentence) + '">' + esc(c.sentence) + '</span>' : '') + '</span>';
    });
    return h + '</span></div>';
  }

  function flagsHtml(n) {
    return (n.flags || []).map(function (f) {
      return '<div class="rs-flag"><span class="dot hollow attn"></span><span>' + esc(U.flagWords(f)) + '</span></div>';
    }).join('');
  }

  function localHtml(n) {   // a note kept on this laptop because it names people: the mark and the one way to share it
    if (!n.local) return '';
    var sh = S.share, id = esc(n.id), foot = sh.foot[n.id];
    var h = '<div class="rs-local"><div class="rs-lmark">Kept on this laptop: names people. The team does not see it.</div>';
    if (sh.ask === n.id) {
      h += '<div class="rs-lask">This note names people. Share it with everyone on the team?</div><div class="rs-lbtns">' +
        '<span class="btn pri' + (sh.busy ? ' off' : '') + '" data-rs="share-go" data-note="' + id + '">Share</span>' +
        '<span class="btn' + (sh.busy ? ' off' : '') + '" data-rs="share-cancel">Cancel</span></div>';
    } else {
      h += '<div class="rs-lbtns"><span class="btn' + (sh.busy ? ' off' : '') + '" data-rs="share-ask" data-note="' + id + '">Share with the team</span></div>';
    }
    if (foot) h += '<div class="rs-lfoot rs-flag"><span class="dot hollow attn"></span><span>' + esc(foot) + '</span></div>';
    return h + '</div>';
  }

  function cardHtml(n, hit) {
    return '<div class="rs-card' + (hit ? ' rs-hit' : '') + '" id="rs-n-' + esc(n.id) + '" data-note="' + esc(n.id) + '">' +
      '<div class="rs-title">' + esc(n.title) + '</div>' +
      '<div class="rs-sum">' + esc(n.summary) + '</div>' + sourceHtml(n) +
      localHtml(n) + linksHtml(n) + citedHtml(n) + flagsHtml(n) + '</div>';
  }

  function seeHtml(queries) {
    if (!queries || !queries.length) return '';
    var h = '<details class="rs-see"' + (S.seeOpen ? ' open' : '') + '><summary data-rs="see-toggle">How this is read</summary><div class="rs-seeb">';
    queries.forEach(function (q) {
      h += '<div class="rs-qn">' + esc(q.name) + '</div><div class="rs-code">' + esc(q.cypher) + '</div>';
    });
    return h + '</div></details>';
  }

  function emptyHtml(a) {
    return '<div class="emptyst"><span class="ic">' + ico(ICON.research) + '</span>' +
      '<b style="color:var(--text)">No research notes yet</b>' +
      '<span class="s12">A research note is something the team read that backs a choice: a thread, a reel, a judge\u2019s talk or a rival entry. ' +
      (App.switchOn('tabs_seven') ? 'An agent' : 'An AI helper') + ' saves one with this command.</span>' +
      (a.command ? '<div class="rs-code">' + esc(a.command) + '</div>' : '') + '</div>';
  }


  // ---- the scorecard and the judgment cards (docs/app-screens.md): shown only with the research switch on ----
  function scorecard(a) {   // the lines to show, or null: no switch, no scorecard or no event
    var sc = a && a.scorecard;
    return App.switchOn('research') && sc && Array.isArray(sc.lines) && sc.lines.length ? sc : null;
  }
  function noteLink(id, label) {
    return '<span class="lk rs-go" data-go="' + esc(noteRoute(id)) + '">' + label + '</span>';
  }
  function aiBy(x) {   // " by the crew's judge (Jonathan's crew) at 12:00": the AI that made it, then the person it works for
    var name = x && x.by ? String(x.by) : '', crew = /^crew /.test(name);
    var who = crew ? 'the crew\u2019s ' + name.slice(5) : name;
    var of = x && x.person ? ' (' + esc(U.personName(x.person)) + '\u2019s ' + (crew ? 'crew' : 'helper') + ')' : '';
    var at = x && x.at ? U.clockTime(x.at) : '';
    return (who ? ' by ' + esc(who) + of : '') + (at ? ' at ' + esc(at) : '');
  }
  function byAt(x) {   // " by Jonathan at 12:00"
    var by = x && x.by ? U.personName(x.by) : '', at = x && x.at ? U.clockTime(x.at) : '';
    return (by ? ' by ' + esc(by) : '') + (at ? (by ? ' at ' : ' at ') + esc(at) : '');
  }
  function personAnswerHtml(l) {   // a judgment or mixed line's answer, under "How we know": the person's own words and who gave them; never a number
    var j = l.judgment, h = '';
    if (!j) return '';
    h += '<div class="rs-sa">' + (j.words ? '<span class="rs-sw">“' + esc(j.words) + '”</span>' : '') + '<span class="s12 t3">' + byAt(j) + '</span></div>';
    if (l.waiting) h += '<div class="s12 t3 rs-sa">There is newer evidence since this answer.</div>';
    else if (!S.jc.st.reopen[l.id]) {   // an answer given earlier can be changed here: the card opens under "Your turn" and signs as any answer does
      h += '<div class="acts rs-sa rs-chg"><span class="btn sm ghost" data-jc="reopen" data-line="' + esc(l.id) + '">Change my answer</span>';
      if (j.answer === 'no' && j.id) h += '<span class="btn sm" data-go="#/new/judgment/' + esc(encodeURIComponent(j.id)) + '">Open in New change</span>';
      h += '</div>';
    }
    return h;
  }
  function statusOf(l) {   // the one status the line shows beside its name: the check's whole points, the person's answer, or what is missing
    var kind = U.judgeKind(l);
    if (kind === 'checkable') {
      var c = l.check;
      if (c && c.given != null) return { text: c.given + ' of ' + l.points, need: false };
      return { text: c && c.unreadable ? 'Could not be read' : 'Not checked yet', need: false };
    }
    var j = l.judgment;
    if (!j) return { text: 'Your answer', need: true };
    return { text: (U.ANSWER_MARK[j.answer] || '') + ' ' + (U.ANSWER_WORD[j.answer] || j.answer), need: false, mark: true };
  }
  function scoreLineHtml(l) {
    var kind = U.judgeKind(l), st = statusOf(l), h = '<div class="rs-sl"><div class="rs-slh"><span class="rs-sn">' + esc(l.name) + '</span>' +
      '<span class="rs-status' + (st.need ? ' rs-need' : '') + '">' + (st.mark ? '<span aria-hidden="true">' + esc(st.text.split(' ')[0]) + '</span> ' + esc(st.text.split(' ').slice(1).join(' ')) : esc(st.text)) + '</span></div>';
    var f = '<div class="s12 t3 rs-sa">' + esc(l.points) + ' points · ' + esc(U.KIND_WORD[kind]) + '</div>';   // what is under "How we know"
    if (l.tagged === false) f += '<div class="s12 t3 rs-sa">No tag was set for this line, so it is treated as a judgment line.</div>';
    if (kind === 'checkable') {
      var c = l.check;
      if (c && c.given != null) {
        var pf = U.proofHtml('check:' + l.id, [['Proof', c.proof ? (safeLink(c.proof) ? '<a class="lk" href="' + esc(safeLink(c.proof)) + '" target="_blank" rel="noopener noreferrer">' + esc(c.proof) + '</a>' : esc(c.proof)) : ''], ['Check', c.id ? '<span class="pf-mono">' + esc(c.id) + '</span>' : '']]);
        f += '<div class="rs-sa"><b>' + esc(c.given) + ' of ' + esc(l.points) + '</b><span class="s12 t3 rs-ai">' + aiBy(c) + '</span>' +
          (c.found ? '<div class="t2 rs-fs">Found: ' + esc(c.found) + '</div>' : '') + pf + '</div>';
      } else if (c && c.unreadable) {
        f += '<div class="rs-sa t2">a check that could not be read</div>';
      } else {
        f += '<div class="rs-sa t2">not checked yet</div>';
      }
    } else {
      if (kind === 'mixed') {
        var fa = l.facts;
        f += fa ? '<div class="rs-sa"><span class="t3">Facts</span> ' + (fa.note ? noteLink(fa.note, esc(fa.title || fa.note)) : esc(fa.title || '')) +
          '<span class="s12 t3 rs-ai">' + aiBy(fa) + '</span>' +
          (fa.summary ? '<div class="t2 rs-fs">' + esc(fa.summary) + '</div>' : '') + '</div>' : '<div class="rs-sa t2">No facts listed yet.</div>';
      }
      f += personAnswerHtml(l);
    }
    return h + U.foldHtml('know:' + l.id, 'How we know', f) + '</div>';
  }
  function scorecardHtml(a) {
    var sc = scorecard(a);
    if (!sc) return '';
    var h = '<div class="rs-cp rs-sc" id="rs-sc"><div class="rs-ct">How we would score now</div>';
    sc.lines.forEach(function (l) { if (l && l.id) h += scoreLineHtml(l); });
    if (sc.total && sc.total.given != null) h += '<div class="rs-st"><b>Total ' + esc(sc.total.given) + ' of ' + esc(sc.total.points) + '</b></div>';
    return h + '</div>';
  }
  function turnLines(a) {   // the cards of moment 1: the newest run has a report and a line waits (answered this visit stay, folded)
    var sc = scorecard(a), runs = (a && a.runs) || [];
    if (!sc) return null;
    var reported = !!(runs[0] && runs[0].report);   // a line waits for the person only after a report; a line the person is changing shows without one
    var asked = U.askedLines(sc), waiting = reported ? S.jc.waiting(asked) : [];
    var shown = asked.filter(function (l) { return (reported && l.waiting) || S.jc.st.done[l.id] || S.jc.st.reopen[l.id]; });
    return waiting.length || shown.length ? { waiting: waiting.length, shown: shown } : null;
  }
  function turnHtml(a) {   // the screen's lead: how many questions wait, then the cards, on the page itself (no panel)
    var t = turnLines(a);
    if (!t) return '';
    return '<div class="rs-turn" id="rs-turn"><div class="rs-kicker">Your turn</div><h1 class="rs-h1">' +
      (t.waiting ? esc(U.plural(t.waiting, 'question waits', 'questions wait')) + ' for the team' : t.shown.some(function (l) { return S.jc.st.reopen[l.id]; }) ? 'Change an answer' : 'All questions answered') + '</h1>' +
      '<p class="rs-sub">The crew gathered the evidence. Whether the entry is actually useful or creative is yours to say, in your own words.</p>' +
      S.jc.cards(t.shown) + '</div>';
  }

  // ---- the crew panel (docs/app-screens.md): shown only with the research switch on ----
  var JOB_WORD = { rules: 'Rules and judges', field: 'Rival entries', problem: 'First-hand accounts',
    'review-1': 'Reviewer 1', 'review-2': 'Reviewer 2', judge: 'Stand-in judge' };
  // a job's state is a word and a mark together, never a colour alone
  var JOB_STATE = { running: ['◔', 'running'], done: ['✓', 'done'], 'sat out': ['–', 'sat out'],
    stopped: ['■', 'stopped'], failed: ['✕', 'failed'] };
  var RULE_FIELDS = [['minutes', 'Minutes', 'minutes'], ['cap_usd', 'Usage cap (dollars)', 'cap_usd'], ['rounds', 'Rounds at most', 'rounds'], ['model', 'Model', 'model']];

  function jobLabel(name) { return JOB_WORD[name] || String(name); }
  function money(n) { return '$' + (Math.round(Number(n) * 100) / 100); }
  function rulesLine(r, edit) {   // the stop rules in plain words
    r = r || {};
    var cap = r.cap_usd != null ? money(r.cap_usd) : 'the usage cap';
    return 'It stops at whichever comes first: ' + (r.minutes != null ? r.minutes + ' minutes' : 'the time box') + ', ' + cap +
      ' of the cost Claude Code reports, ' + (r.rounds != null ? r.rounds : 'the most') + ' rounds, ' +
      (r.saturation != null ? r.saturation : 'two') + ' rounds in a row that add no new link, or every job’s checklist done. A person can also stop it.';
  }
  function effective(defaults) {   // the rules the start would use: the person's typed values over the defaults
    var out = {}, d = defaults || {};
    Object.keys(d).forEach(function (k) { out[k] = d[k]; });
    var e = S.crew.edit;
    Object.keys(e).forEach(function (k) {
      if (k === 'model') { if (String(e[k]).trim() !== '') out[k] = String(e[k]).trim(); }
      else if (/^\d+(\.\d+)?$/.test(String(e[k]).trim())) out[k] = Number(e[k]);
    });
    return out;
  }
  function overrides(defaults) {   // the body of the start: only what the person changed; a plain line when a value is not usable
    var d = defaults || {}, body = {}, e = S.crew.edit, bad = null;
    RULE_FIELDS.forEach(function (f) {
      var k = f[0];
      if (!(k in e)) return;
      var v = String(e[k]).trim();
      if (k === 'model') { if (v !== '' && v !== String(d.model)) body.model = v; return; }
      var n = Number(v);
      var ok = v !== '' && isFinite(n) && n > 0 && (k === 'cap_usd' || Math.floor(n) === n);
      if (!ok) { bad = f[1] + ' must be ' + (k === 'cap_usd' ? 'a number above zero.' : 'a whole number above zero.'); return; }
      if (n !== Number(d[k])) body[k] = n;
    });
    return bad || body;
  }

  function jobHtml(j, here) {
    var st = j.status ? JOB_STATE[j.status] || ['·', String(j.status)] : ['·', here ? 'waiting' : 'not known here'];
    var h = '<div class="rs-job"><div class="rs-jh"><span class="rs-jm" aria-hidden="true">' + esc(st[0]) + '</span><span class="rs-jn">' + esc(jobLabel(j.name)) +
      '</span><span class="rs-js t2">' + esc(st[1]) + '</span></div>';
    var list = j.checklist || [];
    if (list.length) {
      h += '<div class="rs-jl">';
      list.forEach(function (c) {
        h += '<div class="rs-ck' + (c.done ? ' on' : '') + '"><span class="rs-cm" aria-hidden="true">' + (c.done ? '☑' : '☐') + '</span><span>' +
          esc(c.item) + '</span><span class="rs-sr">' + (c.done ? ', done' : ', not done') + '</span></div>';
      });
      h += '</div>';
    }
    return h + '</div>';
  }

  function activeHtml(run) {   // the newest run, when it has no report: running here, started elsewhere, or ended without a report
    var h = '<div class="rs-cp"><div class="rs-ct">';
    var jobs = (run.jobs || []).map(function (j) { return jobHtml(j, run.here); }).join('');
    var started = U.clockTime(run.at);
    if (run.running && run.here !== false) {
      h += 'The crew is researching</div><div class="rs-cs s12 t2">Started' + (run.started_by ? ' by ' + esc(U.personName(run.started_by)) : '') +
        (started ? ' at ' + esc(started) : '') + '. ' + esc(U.plural(run.notes || 0, 'note', 'notes')) + ' saved so far.</div>';
      h += '<div class="rs-cstats">' + (run.round != null ? '<span>Round ' + esc(run.round) + (run.rules && run.rules.rounds != null ? ' of ' + esc(run.rules.rounds) : '') + '</span>' : '') +
        '<span>' + (run.cost_usd != null ? esc(money(run.cost_usd)) + (run.rules && run.rules.cap_usd != null ? ' of ' + esc(money(run.rules.cap_usd)) : '') + ' used so far' : 'Cost not read yet') + '</span></div>';
      h += '<div class="rs-cs s12 t2">' + esc(rulesLine(run.rules)) + '</div><div class="rs-jobs">' + jobs + '</div>';
      h += '<div class="acts rs-cb"><span class="btn' + (S.crew.busy ? ' off' : '') + '" data-rs="crew-stop">Stop the run</span></div>';
    } else if (run.here === false) {
      h += 'A run started on another laptop</div><div class="rs-cs s12 t2">' + (run.started_by ? esc(U.personName(run.started_by)) + ' started it' : 'It was started') +
        (started ? ' at ' + esc(started) : '') + '. Its progress is kept on that laptop, so this one cannot show it or stop it. ' +
        esc(U.plural(run.notes || 0, 'note', 'notes')) + ' saved from it so far.</div>';
    } else {
      h += 'The last run ended without a report</div><div class="rs-cs s12 t2">' + (started ? 'It started at ' + esc(started) + '. ' : '') +
        esc(U.plural(run.notes || 0, 'note', 'notes')) + ' were saved from it.</div><div class="rs-jobs">' + jobs + '</div>';
    }
    return h + '</div>';
  }

  function reportHtml(run) {
    var rep = run.report, h = '<div class="rs-cp"><div class="rs-ct">The crew’s report</div><div class="rs-cs s12 t2">';
    var at = U.clockTime(rep.at);
    h += 'Written' + (at ? ' at ' + esc(at) : '') + '. It stopped on: ' + esc(rep.stopped_by || 'unknown') + '. ' + esc(U.plural(run.notes || 0, 'note', 'notes')) + ' found.</div>';
    var lines = String(rep.text == null ? '' : rep.text).split('\n'), runner = [], told = [];   // the runner's own counts sit behind "Show proof"
    lines.forEach(function (t) { (/^Checked by the runner/.test(t) ? runner : told).push(t); });
    var whole = told.join('\n').trim();   // a long report shows its first lines and the rest under "Whole report"
    h += '<div class="rs-rt' + (whole.length > 280 ? ' rs-rtcut' : '') + '">' + esc(whole) + '</div>' + (whole.length > 280 ? U.foldHtml('report-all:' + rep.id, 'Whole report', '<div class="rs-rt">' + esc(whole) + '</div>') : '') + U.proofHtml('report:' + rep.id, runner.length ? [['Runner', esc(runner.join(' '))]] : []);
    var sug = rep.suggestions || [];
    if (sug.length) {
      h += '<div class="rs-cs t2">Suggested changes. A person checks each one and confirms it.</div>';
      sug.forEach(function (s, i) {
        var goes = (s.goes || []).map(function (g) { return g.title || g.id; });
        var based = (s.based_on || []).length;
        h += '<div class="rs-sg"><div class="rs-sgs">' + esc(s.sentence) + '</div>' +
          (s.reason ? '<div class="rs-sgr s12 t2">' + esc(s.reason) + '</div>' : '') +
          (goes.length ? '<div class="rs-sgr s12 t2">Drops: ' + esc(goes.join(', ')) + '</div>' : '') +
          (based ? '<div class="rs-sgr s12 t3">' + esc('Based on ' + U.plural(based, 'note', 'notes') + '.') + '</div>' : '') +
          '<div class="acts"><span class="btn sm" data-go="#/new/crew/' + esc(encodeURIComponent(rep.id)) + '/' + i + '">Open in New change</span></div></div>';
      });
    } else {
      h += '<div class="rs-cs s12 t2">The crew has no change to suggest.</div>';
    }
    var marks = rep.marks || [];
    if (marks.length) {
      h += '<div class="rs-cs t2">The stand-in judge drafted ' + esc(U.plural(marks.length, 'mark', 'marks')) + ' for which part answers which scoring line.</div>' +
        '<div class="acts"><span class="btn sm" data-go="#/event">Review the drafted marks</span></div>';
    }
    return h + '</div>';
  }

  function startHtml(c, runs) {
    var h = '<div class="rs-cp"><div class="rs-ct">Research and challenge this idea</div>';
    h += '<div class="rs-cs s12 t2">A small crew of ' + (App.switchOn('tabs_seven') ? 'agents' : 'AI helpers') + ' researches the idea on its own and argues against it. Every finding is saved as a research note. ' +
      'They stop at a set point and hand over a short report with suggested changes. Helpers draft; only people confirm.</div>';
    if (!c.can_start) {
      return h + '<div class="note rs-cwarn">' + esc(c.why_not || 'The crew cannot start on this laptop.') + '</div></div>';
    }
    var d = c.defaults || {}, k = S.crew, ch = c.choice;
    h += '<div class="rs-jobs rs-jobnames">' + (c.jobs || []).map(function (j) { return '<span class="tag">' + esc(jobLabel(j)) + '</span>'; }).join(' ') + '</div>';
    if (ch) {   // the orchestrator decides: no fields, one line that says what it chose and why (a person changes it in Talk)
      var chosen = String(ch.line || '');
      if (k.confirm) {
        h += '<div class="rs-ask"><b>Start the crew?</b> It runs on your own Claude Code login, on this laptop, and uses your Claude Code usage. ' + esc(chosen) +   // stand-in words (picks page)
          ' The cost is the figure Claude Code reports; on a subscription it is a measure of use, not money charged.</div>' +   // stand-in words (picks page)
          '<div class="acts rs-cb"><span class="btn pri' + (k.busy ? ' off' : '') + '" data-rs="crew-go">Start the run</span>' +
          '<span class="btn ghost' + (k.busy ? ' off' : '') + '" data-rs="crew-cancel">Cancel</span></div>';
      } else {
        h += '<div class="acts rs-cb"><span class="btn pri" data-rs="crew-ask">' + (runs.length ? 'Research and challenge it again' : 'Research and challenge this idea') + '</span></div>' +   // stand-in words (picks page)
          '<div class="rs-cs s12 t2 rs-chosen">' + esc(chosen) + '</div>';
      }
      return h + '</div>';
    }
    var eff = effective(d);
    h += '<div class="rs-rules">';
    RULE_FIELDS.forEach(function (f) {
      var v = f[0] in k.edit ? k.edit[f[0]] : (d[f[0]] != null ? d[f[0]] : '');
      h += '<label class="s12 t2">' + esc(f[1]) + '<input class="rs-in" type="text" data-rf="' + f[0] + '" value="' + esc(v) + '"></label>';
    });
    h += '</div><div class="rs-cs s12 t2">' + esc(rulesLine(eff)) + '</div>';
    if (k.confirm) {
      h += '<div class="rs-ask"><b>Start the crew?</b> It runs on your own Claude Code login, on this laptop, and uses your Claude Code usage. ' +   // stand-in words (picks page)
        esc(rulesLine(eff)) + ' The cost is the figure Claude Code reports; on a subscription it is a measure of use, not money charged.</div>' +
        '<div class="acts rs-cb"><span class="btn pri' + (k.busy ? ' off' : '') + '" data-rs="crew-go">Start the run</span>' +
        '<span class="btn ghost' + (k.busy ? ' off' : '') + '" data-rs="crew-cancel">Cancel</span></div>';
    } else {
      h += '<div class="acts rs-cb"><span class="btn pri" data-rs="crew-ask">' + (runs.length ? 'Research and challenge it again' : 'Research and challenge this idea') + '</span></div>';   // stand-in words (picks page)
    }
    return h + '</div>';
  }

  function crewHtml(a) {
    if (!App.switchOn('research') || !a || !a.crew) return '';
    var runs = a.runs || [], newest = runs[0] || null, h = '', running = !!(newest && newest.running && newest.here !== false);
    if (newest && !newest.report) h += activeHtml(newest);
    var reported = null;
    runs.forEach(function (r) { if (!reported && r.report) reported = r; });
    if (reported) h += reportHtml(reported);
    if (!running) h += startHtml(a.crew, runs);
    var foot = S.crew.foot, err = a.crew.last_error;
    // a start that made no run: the runner's own refusal stands in place of "The crew has started."
    if (err && !running && (!foot || foot.started)) foot = { text: String(err), bad: true };
    if (foot) h += '<div class="note rs-cfoot' + (foot.bad ? ' rs-cwarn' : '') + '">' + esc(foot.text) + '</div>';
    return h;
  }

  function why(r, fallback) {
    var b = r && r.body;
    return b && (b.reason || b.headline) ? String(b.reason || b.headline) : fallback + ' (the server answered ' + (r ? r.status : 'nothing') + ').';
  }
  function refreshNow() {
    App.get('/api/research').then(function (j) { if (S) { S.ans = j; App.redraw(); } }, function () { /* the watch asks again */ });
  }
  function startRun() {
    var c = S && S.crew, a = S && S.ans;
    if (!c || c.busy || !a || !a.crew) return;
    // with a choice from the server the body is empty: the route starts the run with that same choice
    var body = a.crew.choice ? {} : overrides(a.crew.defaults);
    if (typeof body === 'string') { c.foot = { text: body, bad: true }; c.confirm = false; return App.redraw(); }
    c.busy = true; c.foot = null;
    App.redraw();
    App.post('/api/research/crew', body).then(function (r) {
      if (!S) return;
      if (r.status === 202) { c.confirm = false; c.edit = {}; c.foot = { text: 'The crew has started.', started: true }; refreshNow(); }
      else if (r.status === 409) c.foot = { text: why(r, 'A run is already running'), bad: true };
      else if (r.status === 422) c.foot = { text: why(r, 'The crew cannot start'), bad: true };
      else c.foot = { text: why(r, 'The crew did not start'), bad: true };
    }, function () { if (S) c.foot = { text: 'The server could not be reached.', bad: true }; })
      .then(function () { if (S) { c.busy = false; App.redraw(); } });
  }
  function shareNote(id) {
    var sh = S && S.share;
    if (!sh || sh.busy || sh.ask !== id) return;
    sh.busy = true; delete sh.foot[id];
    App.redraw();
    App.post('/api/research/share', { note: id }).then(function (r) {
      if (!S) return;
      sh.ask = null;
      if (r.status === 200 || r.status === 201) refreshNow();
      else sh.foot[id] = why(r, 'The note was not shared');
    }, function () { if (S) { sh.ask = null; sh.foot[id] = 'The server could not be reached.'; } })
      .then(function () { if (S) { sh.busy = false; App.redraw(); } });
  }
  function stopRun() {
    var c = S && S.crew;
    if (!c || c.busy) return;
    c.busy = true; c.foot = null;
    App.redraw();
    App.post('/api/research/crew/stop', {}).then(function (r) {
      if (!S) return;
      if (r.status === 200 && r.body && r.body.stopped) { c.foot = { text: 'The run is stopping. Its report follows.' }; refreshNow(); }
      else if (r.status === 200) c.foot = { text: 'No run is running on this laptop, so there is nothing to stop.' };
      else c.foot = { text: why(r, 'The run was not stopped'), bad: true };
    }, function () { if (S) c.foot = { text: 'The server could not be reached.', bad: true }; })
      .then(function () { if (S) { c.busy = false; App.redraw(); } });
  }

  function notesHtml(a, open) {   // the research notes as rows: a title, two lines of summary, "Source" folded, what each is about
    var notes = a.notes || [];
    if (!notes.length) return emptyHtml(a);
    var h = '<div class="rs-h2">Research notes <span class="rs-n">' + notes.length + '</span></div><div class="s12 t3 rs-note">' +
      esc(U.plural(notes.length, 'note', 'notes')) + ', newest first.</div><div class="rs-list">';
    var tied = notes.filter(function (n) { return shownLinks(n).length; });
    var loose = notes.filter(function (n) { return !shownLinks(n).length; });
    tied.forEach(function (n) { h += cardHtml(n, open === n.id); });
    h += '</div>';
    if (loose.length) {   // notes that link to nothing: their own group, after the others
      h += '<div class="rs-loose" id="rs-loose"><div class="rs-loosehead">Not linked to the plan</div>' +
        '<div class="s12 t3 rs-note">Saved for the team but not tied to a part, a scoring line or a change.</div><div class="rs-list">';
      loose.forEach(function (n) { h += cardHtml(n, open === n.id); });
      h += '</div></div>';
    }
    return h;
  }

  // the screen is Product's grid: a main column (the questions, then the notes) and a right column that supports it
  function html(ctx) {
    var a = S.ans;
    if (!a) return '<div class="rs-wrap"></div>';
    var side = scorecardHtml(a) + '<div id="rs-crew">' + crewHtml(a) + '</div>';
    var main = turnHtml(a);
    if (a.kinds === false) {
      main += '<div class="rs-plain">This copy’s kinds have no research notes yet. Run ./start: it offers the newer kinds file.</div>';
    } else {
      main += notesHtml(a, ctx && ctx.params && ctx.params[0] ? ctx.params[0] : null) + seeHtml(a.queries);
    }
    return '<div class="rs-wrap" id="rs-wrap"><div class="rs-main" id="rs-main"><div class="rs-inner">' + main + '</div></div>' +
      '<aside class="rs-side" id="rs-side">' + side + '</aside></div>';
  }

  function toNote(ctx) {   // a link with a note's id scrolls to that note once
    var id = ctx && ctx.params && ctx.params[0] ? ctx.params[0] : null;
    if (!id || !S.ans || S.scrolled === id) return;
    var n = typeof document !== 'undefined' && document.getElementById ? document.getElementById('rs-n-' + id) : null;
    if (!n) return;
    S.scrolled = id;
    if (n.scrollIntoView) n.scrollIntoView({ block: 'center' });
  }

  function onClick(e) {
    if (!S) return;
    if (S.jc.click(e)) {   // "Change my answer" sits in the scorecard: its card opens under "Your turn", which is brought into view
      var r = e.target && e.target.closest ? e.target.closest('[data-jc="reopen"]') : null;
      var t = r && typeof document !== 'undefined' && document.getElementById ? document.getElementById('rs-turn') : null;
      if (t && t.scrollIntoView) t.scrollIntoView({ block: 'start' });
      return;
    }
    var n = e.target && e.target.closest ? e.target.closest('[data-rs]') : null;
    if (!n) return;
    var a = n.getAttribute('data-rs');
    if (a === 'see-toggle') S.seeOpen = !S.seeOpen;
    else if (a === 'crew-ask') { S.crew.confirm = true; S.crew.foot = null; App.redraw(); }
    else if (a === 'crew-cancel') { S.crew.confirm = false; App.redraw(); }
    else if (a === 'crew-go') startRun();
    else if (a === 'crew-stop') stopRun();
    else if (a === 'share-ask') { S.share.ask = n.getAttribute('data-note'); delete S.share.foot[S.share.ask]; App.redraw(); }
    else if (a === 'share-cancel') { S.share.ask = null; App.redraw(); }
    else if (a === 'share-go') shareNote(n.getAttribute('data-note'));
  }
  function onInput(e) {   // a stop rule typed over its default; only what differs from the default is sent
    if (S && S.jc.input(e)) return;
    var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-rf') : null;
    if (f == null || !S) return;
    S.crew.edit[f] = String(t.value == null ? '' : t.value);
    S.crew.foot = null;
    App.redraw();
  }

  var def = {
    built: true, nav: 'research',
    topbar: function () { return '<div class="crumb"><span>Research</span></div><span class="grow"></span>' + U.topRight('Search'); },
    mount: function (el, ctx) {
      S = fresh();
      S.jc = App.judgeCards({ lines: function () { var sc = S && scorecard(S.ans); return sc ? sc.lines : []; }, redraw: App.redraw, refresh: refreshNow, fold: true });
      var mine = S;
      S.watch = App.watch('/api/research', EVERY_MS, function (json) { if (S === mine) S.ans = json; });
      S.ans = S.watch.last();
      listeners = [['click', onClick], ['input', onInput], ['pointerdown', onPointer], ['keydown', onAnyKey]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
    },
    draw: function (el, ctx) {
      if (!S) return;
      var out = html(ctx);
      if (el._html !== out) {
        var cols = ['.rs-main', '.rs-side'], scrolls = cols.map(function (c) { var b = el.querySelector ? el.querySelector(c) : null; return b ? b.scrollTop : 0; });
        var act = typeof document !== 'undefined' ? document.activeElement : null;
        var key = act && act.getAttribute ? act.getAttribute('data-rf') : null, s0, s1;
        if (key != null) { s0 = act.selectionStart; s1 = act.selectionEnd; }
        App.keepJudgeFocus(el, function () { U.setHtml(el, out); });
        cols.forEach(function (c, i) {   // a redraw keeps each column's scroll position
          var again = el.querySelector ? el.querySelector(c) : null;
          if (again && scrolls[i]) again.scrollTop = scrolls[i];
        });
        if (key != null && el.querySelector) {
          var inp = el.querySelector('[data-rf="' + key + '"]');
          if (inp) { inp.focus(); try { inp.setSelectionRange(s0, s1); } catch (e2) { /* not a text field */ } }
        }
      }
      toNote(ctx);
    },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      pointerMode(false);
      if (S && S.watch) S.watch.stop();
      S = null;
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    safeLink: safeLink
  };
  App.screen('research', def);
})();
