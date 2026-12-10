// The Video screen (#/video, docs/app-screens.md): the make of the team's demo video, step by step, and the notes of the
// check on a cut. It also draws the Demo screen's "Demo video" row (App.videoRow) and Talk's "Check our video" button
// (App.videoOffer). It reads GET /api/video (docs/page-data.md) and writes only the POST /api/video routes
// (docs/app-writes.md). Every text from the server is set as text, never as markup. A classic script that registers with
// window.App. With the switch `video` off the screen has no address, the row and the button draw nothing, and nothing
// is asked of the server.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, clockTime = U.clockTime;

  var EVERY_MS = 3000;           // the answer is read again this often while the screen is shown
  var STEPS = ['script', 'film', 'moments', 'picks', 'voice', 'render', 'notes'];
  var CHECKS = ['frames', 'transcript', 'timing', 'eye'];

  // stand-in words (picks page): every line a person reads on this screen, the row and Talk's button
  var W = {
    title: 'Demo video',
    make: 'Make our demo video',
    open: 'Open the Video screen',
    unreachable: 'The server could not be reached.',
    noMake: 'No demo video has been made yet.',
    running: 'Running now: ',
    lastEnded: 'The last step ended: ',
    notStarted: 'not started',
    noCut: 'No cut has been drawn yet.',
    sScript: 'Script', sFilm: 'Film', sChoices: 'Choices', sVoice: 'Voice', sCut: 'Cut', sAnother: 'Check another video',
    sRules: 'Rules', sNotes: 'Notes on the cut',
    draft: 'Draft the script', redraft: 'Draft it again', approve: 'Approve the words', approveAsk: 'Approve these lines? Any change to a line asks for a new approval.',
    approveYes: 'Yes, approve', approveNo: 'Not yet', saveLine: 'Save this line', dropLine: 'Drop this line', addLine: 'Add a line',
    approvedBy: function (who, at) { return 'Approved by ' + who + (at ? ' at ' + at : '') + '.'; },
    notApproved: 'The lines are not approved yet.',
    noLines: 'There are no script lines yet.',
    filmAddress: 'Address of the team’s app to film', filmGo: 'Film the screens',
    makeMoments: 'Make the moments', makePicks: 'Make the picks page', picksOpen: 'Open the picks page',
    notPicked: 'not picked yet',
    voicePath: 'Path of a take, or of a folder of clips, on this laptop', voiceGo: 'Use this voice',
    voiceHint: 'A file is one take, split into lines at its silences; a folder is one clip for each line.',
    draw: 'Draw the cut', cutNotes: function (n, cut, at) { return n + (n === 1 ? ' note' : ' notes') + ' on ' + cut + (at ? ', checked ' + at : ''); },
    keepPart: 'Keep as a part on the plan', keepRule: 'Keep this as a rule?', ruleWords: function (w) { return 'The rule would read: “' + w + '”'; },
    yes: 'Yes', no: 'No', keptAs: function (id) { return 'Kept as rule ' + id + '.'; }, notKept: 'Not kept as a rule.',
    byCode: 'measured', byHelper: 'judged on the frames', byTeam: 'the team’s note',
    forPerson: 'For a person to look at', noNotes: 'The check found nothing to note.',
    noteAt: 'Add a note at this time', noteWords: 'What should change at this moment?', noteTime: 'Time (such as 0:41)',
    noteNeed: 'Write the note’s words first.',
    ruleAdd: 'Add a rule', ruleWordsLabel: 'The rule in one line', ruleWhy: 'Why it matters, in one plain line',
    ruleSave: 'Save the rule', ruleOn: 'On', ruleOff: 'Off', rulesFold: 'The rules',
    anotherPath: 'Path of a video on this laptop, or the address of a video file', anotherGo: 'Check this video',
    row: function (what, state, reason) { return what + ': ' + state + (reason ? ' (' + reason + ')' : ''); },
    started: 'Started: checking our video. It takes a few minutes.', talkWait: 'Starting the check…',
    why: 'Why: ', waiting: 'Working…', runningTag: 'Running', newLine: 'New line', crumbDemo: 'Demo', sMoments: 'Moments', sPicks: 'Picks', sNotesStep: 'Notes',
    otherVideo: 'another video', theVideo: 'the video', checkOur: 'Check our video', checkKind: 'check', search: 'Search'
  };
  var LABEL = { script: W.sScript, film: W.sFilm, moments: W.sMoments, picks: W.sPicks, voice: W.sVoice, render: W.sCut, notes: W.sNotesStep };

  var S = null;                  // the shown screen's state; null when it is not shown
  var listeners = null;
  var cache = { ans: null, at: 0, busy: false };   // the row's own read of GET /api/video
  var checking = {};             // Talk turns whose check was posted: id -> the answer's line

  function on() { return !!(window.App && App.switchOn && App.switchOn('video')); }
  function fresh() {
    return { ans: null, watch: null, edits: {}, approve: false, busy: false, foot: {}, adding: false, rule: { open: false, words: '', why: '', check: 'frames' },
      rulesOpen: false, rf: {}, jumped: null, noteText: '', noteAt: '', lineNew: '' };
  }
  function fmtTime(sec) {
    var t = Math.max(0, Math.round(Number(sec) || 0)), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
    return (h ? h + ':' + (m < 10 ? '0' : '') : '') + m + ':' + (s < 10 ? '0' : '') + s;
  }
  function stepOf(a, name) { return (a && a.make && a.make.steps && a.make.steps[name]) || { state: W.notStarted, reason: '' }; }
  function newestCut(a) { var c = a && a.make && a.make.cuts ? a.make.cuts : []; return c.length ? c[c.length - 1] : null; }
  function cutWords(cut) { var m = cut && /(\d+)/.exec(cut.name || ''); return m ? 'cut ' + m[1] : (cut ? cut.name : ''); }
  function checkCut(a) {   // the cut the newest check is about, or null (a check of some other video)
    var cut = newestCut(a), c = a && a.check;
    return cut && c && String(c.input || '').indexOf(cut.name) >= 0 ? cut : null;
  }
  function fileUrl(folder, name) { return '/api/video/file/' + encodeURIComponent(folder) + '/' + encodeURIComponent(name); }
  function refusal(r) { return (r && r.body && (r.body.reason || r.body.error)) || ('The server answered ' + (r ? r.status : 'nothing') + '.'); }

  // ---- the Demo screen's row ----
  function loadRow(redraw) {
    var now = Date.now();
    if (cache.busy || (cache.ans && now - cache.at < EVERY_MS)) return;
    cache.busy = true;
    App.get('/api/video').then(function (j) { cache.ans = j; cache.at = Date.now(); }, function () { /* the row stays as it was */ })
      .then(function () { cache.busy = false; if (redraw) redraw(); });
  }
  function rowHtml(a) {
    var h = '<div class="vd-row"><div class="vd-rh">' + esc(W.title) + '</div>';
    if (!a.make) {
      var off = !a.can_make;
      h += '<div class="vd-rl"><span class="btn pri' + (off ? ' off' : '') + '" role="button" tabindex="0" data-vd="row-make">' + esc(W.make) + '</span>' +
        (off && a.why_not ? '<span class="vd-why t2">' + esc(a.why_not) + '</span>' : '') + '</div>';
      return h + '</div>';
    }
    var line = '', run = a.running;
    if (run) line = W.running + run.what;
    else {
      var pick = null;
      STEPS.forEach(function (n) { if (stepOf(a, n).state !== W.notStarted) pick = n; });
      line = pick ? W.row(LABEL[pick], stepOf(a, pick).state, stepOf(a, pick).reason) : W.row(W.title, W.notStarted, '');
    }
    var c = a.check;
    if (c) {
      var cut = checkCut(a) || newestCut(a);
      line += '. ' + W.cutNotes((c.notes || []).length, cut ? cutWords(cut) : W.otherVideo, clockTime(c.at));
    }
    return h + '<div class="vd-rl"><span class="vd-line">' + esc(line) + '</span><span class="lk vd-link" role="button" tabindex="0" data-go="#/video">' +
      esc(W.open) + '</span></div></div>';
  }
  App.videoRow = function (redraw) {
    if (!on()) return '';
    loadRow(redraw);
    return cache.ans && cache.ans.switch ? rowHtml(cache.ans) : '';
  };

  // ---- Talk's button ----
  App.videoOffer = function (t) {
    var o = t && t.video_offer;
    if (!on() || !o || !o.make || !o.cut || t.mine === false) return '';
    var said = checking[t.id];
    if (said && said.done) return '<div class="vd-offer"><div class="t2">' + esc(said.done) + '</div></div>';
    return '<div class="vd-offer"><span class="btn sm' + (said && !said.err ? ' off' : '') + '" role="button" tabindex="0" data-vd="talk-check" data-turn="' + esc(t.id) +
      '" data-make="' + esc(o.make) + '" data-cut="' + esc(o.cut) + '">' + esc(o.line || W.checkOur) + '</span>' +
      (said && !said.err ? '<div class="t2">' + esc(W.talkWait) + '</div>' : '') + (said && said.err ? '<div class="note vd-warn">' + esc(said.err) + '</div>' : '') + '</div>';
  };
  function talkCheck(n) {
    var id = n.getAttribute('data-turn');
    if (checking[id]) return;
    checking[id] = {};
    App.redraw();
    App.post('/api/video/check', { make: n.getAttribute('data-make'), cut: n.getAttribute('data-cut') }).then(function (r) {
      if (r.status === 202 || r.status === 200) checking[id] = { done: W.started };
      else { checking[id] = { err: refusal(r) }; setTimeout(function () { delete checking[id]; App.redraw(); }, 6000); }
    }, function () { checking[id] = { err: W.unreachable }; setTimeout(function () { delete checking[id]; App.redraw(); }, 6000); })
      .then(function () { App.redraw(); });
  }

  // ---- the screen ----
  function tagState(st, running) {
    if (running) return '<span class="tag vd-tag vd-run">' + esc(W.runningTag) + '</span>';
    var cls = st.state === 'done' ? 'go' : st.state === 'failed' ? 'stop' : st.state === 'needs a person' ? 'attn' : '';
    return '<span class="tag vd-tag' + (cls ? ' vd-' + cls : '') + '">' + esc(st.state) + '</span>';
  }
  function btn(label, action, attrs, off, pri) {
    return '<span class="btn' + (pri ? ' pri' : '') + (off ? ' off' : '') + '" role="button" tabindex="0" data-vd="' + action + '"' + (attrs || '') + '>' + esc(label) + '</span>';
  }
  function section(key, title, st, body, running) {
    return '<section class="vd-sec" data-vd-sec="' + key + '"><div class="vd-sh"><span class="vd-st">' + esc(title) + '</span>' + (st ? tagState(st, running) : '') + '</div>' +
      (st && st.reason ? '<div class="vd-reason t2">' + esc(st.reason) + '</div>' : '') + body + '</section>';
  }
  function foot(key) { return S.foot[key] ? '<div class="note vd-warn">' + esc(S.foot[key]) + '</div>' : ''; }
  function busyAll(a) { return !!(a.running || S.busy); }

  function scriptHtml(a) {
    var sc = a.script, body = '', off = busyAll(a);
    if (!sc || !sc.lines.length) {
      body += '<div class="t2">' + esc(W.noLines) + '</div><div class="vd-acts">' + btn(W.draft, 'step-script', '', off || !a.can_make, true) + '</div>';
    } else {
      sc.lines.forEach(function (x) {
        var text = Object.prototype.hasOwnProperty.call(S.edits, x.id) ? S.edits[x.id] : x.words;
        var changed = text !== x.words;
        body += '<div class="vd-line-row"><span class="vd-ln t3">' + esc(x.id) + '</span><textarea class="vd-in" rows="2" maxlength="1000" data-vf="line:' + esc(x.id) + '">' + esc(text) + '</textarea>' +
          '<span class="vd-lacts">' + (changed ? btn(W.saveLine, 'line-save', ' data-id="' + esc(x.id) + '"', off) : '') + btn(W.dropLine, 'line-drop', ' data-id="' + esc(x.id) + '"', off) + '</span></div>';
      });
      body += '<div class="vd-acts">' + btn(W.addLine, 'line-add', ' data-id="' + esc(sc.lines[sc.lines.length - 1].id) + '"', off);
      if (!sc.approved) {
        if (S.approve) body += '<span class="vd-ask">' + esc(W.approveAsk) + ' ' + btn(W.approveYes, 'approve-yes', '', off, true) + ' ' + btn(W.approveNo, 'approve-no', '') + '</span>';
        else body += btn(W.approve, 'approve', '', off, true);
      } else body += btn(W.redraft, 'step-redraft', '', off || !a.can_make);
      body += '</div>';
      body += '<div class="vd-appr t2">' + esc(sc.approved ? W.approvedBy(sc.approved_by, sc.approved_at ? clockTime(sc.approved_at) : '') : W.notApproved) + '</div>';
    }
    return section('script', W.sScript, stepOf(a, 'script'), body + foot('script'), a.running && a.running.what === 'script');
  }
  function filmHtml(a) {
    var off = busyAll(a) || !a.can_make || !!a.why_not_pages;
    var body = '<div class="vd-f"><input class="vd-in vd-one" type="text" data-vf="film-address" placeholder="' + esc(W.filmAddress) + '" value="' + esc(S.rf.film || '') + '" aria-label="' + esc(W.filmAddress) + '">' +
      btn(W.filmGo, 'step-film', '', off) + '</div>' + (a.why_not_pages ? '<div class="note">' + esc(a.why_not_pages) + '</div>' : '') + foot('film');
    return section('film', W.sFilm, stepOf(a, 'film'), body, a.running && a.running.what === 'film');
  }
  function choicesHtml(a) {
    var off = busyAll(a) || !a.can_make, mk = a.make, body = '';
    var ms = stepOf(a, 'moments'), ps = stepOf(a, 'picks');
    if (ms.state !== 'done') body += '<div class="vd-acts">' + btn(W.makeMoments, 'step-moments', '', off || !(a.script && a.script.approved)) + '</div>';
    else if (mk && !mk.picks_page) body += '<div class="vd-acts">' + btn(W.makePicks, 'step-picks', '', off) + '</div>';
    if (mk && mk.picks_page) body += '<div class="vd-acts"><a class="btn pri" href="' + esc(mk.picks_page) + '" target="_blank" rel="noopener">' + esc(W.picksOpen) + '</a></div>';
    (a.moments || []).forEach(function (m) {
      body += '<div class="vd-pick' + (m.open ? ' vd-open' : '') + '"><span class="vd-ln t3">' + esc(m.id) + '</span><span class="vd-pw">' + esc(m.words || '') + '</span><span class="t2">' + esc(m.pick || W.notPicked) + '</span></div>';
    });
    return section('choices', W.sChoices, ps.state === 'not started' ? ms : ps, body + foot('choices'), a.running && /^(moments|picks)$/.test(a.running.what));
  }
  function voiceHtml(a) {
    var body = '<div class="vd-f"><input class="vd-in vd-one" type="text" data-vf="voice" placeholder="' + esc(W.voicePath) + '" value="' + esc(S.rf.voice || '') + '" aria-label="' + esc(W.voicePath) + '">' +
      btn(W.voiceGo, 'voice', '', busyAll(a) || !(S.rf.voice || '').trim()) + '</div><div class="note">' + esc(W.voiceHint) + '</div>' + foot('voice');
    return section('voice', W.sVoice, stepOf(a, 'voice'), body, false);
  }
  function noteList(a, playable) {
    var c = a.check, items = [];
    if (c) (c.notes || []).forEach(function (n) { items.push({ at: Number(n.at) || 0, kind: n.by === 'helper' ? 'helper' : 'code', n: n }); });
    (a.notes || []).forEach(function (n) { items.push({ at: Number(n.at) || 0, kind: 'team', n: n }); });
    items.sort(function (x, y) { return x.at - y.at; });
    var h = '';
    if (c) h += '<div class="vd-nh t2">' + esc(W.cutNotes((c.notes || []).length, checkCut(a) ? cutWords(checkCut(a)) : String(c.input || W.theVideo), clockTime(c.at))) + '</div>';
    if (c && !(c.notes || []).length && !(a.notes || []).length) h += '<div class="t2">' + esc(W.noNotes) + '</div>';
    items.forEach(function (it) { h += it.kind === 'team' ? teamNoteHtml(a, it.n) : checkNoteHtml(a, it.n); });
    if (c && (c.for_a_person || []).length) {
      h += '<div class="vd-fp"><div class="vd-nh t2">' + esc(W.forPerson) + '</div>' + c.for_a_person.map(function (r) { return '<div class="vd-fpr">' + esc(r.words) + '</div>'; }).join('') + '</div>';
    }
    return '<div class="vd-notes" data-playable="' + (playable ? '1' : '0') + '">' + h + '</div>';
  }
  function checkNoteHtml(a, n) {
    var c = a.check;
    var pic = n.frame ? '<img class="vd-frame" alt="" loading="lazy" src="' + esc(fileUrl(c.id, n.frame)) + '">' : '';
    return '<div class="vd-note" role="button" tabindex="0" data-vd="jump" data-at="' + esc(n.at) + '"><span class="vd-at">' + esc(fmtTime(n.at)) + '</span>' + pic +
      '<div class="vd-nb"><div class="vd-says">' + esc(n.says || '') + '</div><div class="vd-rule t2">' + esc(n.words || '') + '</div>' +
      (n.evidence ? '<div class="vd-ev t3">' + esc(n.evidence) + '</div>' : '') + '<div class="vd-by t3">' + esc(n.by === 'helper' ? W.byHelper : W.byCode) + '</div></div></div>';
  }
  function teamNoteHtml(a, n) {
    var off = busyAll(a), p = n.proposed, asked = n.kept === true || n.kept === false;
    var h = '<div class="vd-note vd-team" role="button" tabindex="0" data-vd="jump" data-at="' + esc(n.at) + '"><span class="vd-at">' + esc(fmtTime(n.at)) + '</span><div class="vd-nb">' +
      '<div class="vd-says">' + esc(n.words || '') + '</div><div class="vd-by t3">' + esc(W.byTeam) + (n.by ? ': ' + esc(n.by) : '') + '</div>';
    h += '<div class="vd-acts">' + btn(W.keepPart, 'note-part', ' data-note="' + esc(n.id) + '"', S.busy);
    if (n.kept === true) h += '<span class="t2">' + esc(W.keptAs(n.rule || '')) + '</span>';
    else if (n.kept === false) h += '<span class="t2">' + esc(W.notKept) + '</span>';
    h += '</div>';
    if (!asked && p && p.keep && p.words) {
      h += '<div class="vd-keep"><div class="t2">' + esc(W.keepRule) + ' ' + esc(W.ruleWords(p.words)) + '</div><div class="vd-acts">' +
        btn(W.yes, 'keep-yes', ' data-note="' + esc(n.id) + '"', off, true) + btn(W.no, 'keep-no', ' data-note="' + esc(n.id) + '"', off) + '</div></div>';
    }
    return h + foot('note:' + n.id) + '</div></div>';
  }
  function cutHtml(a) {
    var cut = newestCut(a), off = busyAll(a) || !a.can_make, body = '';
    body += '<div class="vd-acts">' + btn(W.draw, 'step-render', '', off, true) + '</div>';
    var play = checkCut(a);
    if (cut) {
      body += '<div class="vd-cut"><video id="vd-player" class="vd-video" controls preload="metadata" src="' + esc(cut.url) + '"></video></div>';
      body += '<div class="vd-nf"><input class="vd-in vd-time" type="text" data-vf="note-at" placeholder="' + esc(W.noteTime) + '" value="' + esc(S.noteAt) + '" aria-label="' + esc(W.noteTime) + '">' +
        '<input class="vd-in vd-one" type="text" data-vf="note-words" placeholder="' + esc(W.noteWords) + '" value="' + esc(S.noteText) + '" aria-label="' + esc(W.noteWords) + '">' +
        btn(W.noteAt, 'note-add', '', S.busy) + '</div>' + foot('note');
    } else body += '<div class="t2">' + esc(W.noCut) + '</div>';
    if (play || (cut && !a.check && (a.notes || []).length)) body += noteList(a, true);
    return section('cut', W.sCut, stepOf(a, 'render'), body + foot('cut'), a.running && a.running.what === 'render');
  }
  function anotherHtml(a) {
    var body = '<div class="vd-f"><input class="vd-in vd-one" type="text" data-vf="another" placeholder="' + esc(W.anotherPath) + '" value="' + esc(S.rf.another || '') + '" aria-label="' + esc(W.anotherPath) + '">' +
      btn(W.anotherGo, 'another', '', busyAll(a) || !a.can_make || !(S.rf.another || '').trim()) + '</div>' + foot('another');
    if (a.check && !checkCut(a)) body += noteList(a, false);
    return section('another', W.sAnother, null, body, a.running && a.running.what === 'check');
  }
  function rulesHtml(a) {
    var open = S.rulesOpen, rules = a.rules || [];
    var h = '<section class="vd-sec"><div class="vd-fold' + (open ? ' vd-on' : '') + '"><div class="vd-fh" data-vd="rules-fold" role="button" tabindex="0" aria-expanded="' + (open ? 'true' : 'false') + '"><span class="vd-chev"></span>' +
      esc(W.rulesFold) + ' <span class="t3">' + rules.length + '</span></div>';
    if (open) {
      h += '<div class="vd-fb">';
      rules.forEach(function (r) {
        h += '<div class="vd-rule-row' + (r.on ? '' : ' vd-offrule') + '"><span class="vd-ln t3">' + esc(r.id) + '</span><div class="vd-rw"><div>' + esc(r.words) + '</div><div class="t3">' +
          esc(r.check + ' · ' + r.source + (r.evidence ? ' · ' + r.evidence : '')) + '</div></div>' +
          '<span class="btn sm" role="button" tabindex="0" data-vd="rule-toggle" data-id="' + esc(r.id) + '" data-on="' + (r.on ? '1' : '0') + '" aria-pressed="' + (r.on ? 'true' : 'false') + '">' + esc(r.on ? W.ruleOn : W.ruleOff) + '</span></div>';
      });
      if (S.rule.open) {
        h += '<div class="vd-rf"><input class="vd-in vd-one" type="text" data-vf="rule-words" placeholder="' + esc(W.ruleWordsLabel) + '" value="' + esc(S.rule.words) + '" aria-label="' + esc(W.ruleWordsLabel) + '">' +
          '<input class="vd-in vd-one" type="text" data-vf="rule-why" placeholder="' + esc(W.ruleWhy) + '" value="' + esc(S.rule.why) + '" aria-label="' + esc(W.ruleWhy) + '">' +
          '<select class="vd-in vd-sel" data-vf="rule-check" aria-label="' + esc(W.checkKind) + '">' + CHECKS.map(function (c) { return '<option' + (c === S.rule.check ? ' selected' : '') + '>' + c + '</option>'; }).join('') + '</select>' +
          btn(W.ruleSave, 'rule-save', '', S.busy || !S.rule.words.trim() || !S.rule.why.trim(), true) + '</div>';
      } else h += '<div class="vd-acts">' + btn(W.ruleAdd, 'rule-new', '') + '</div>';
      h += foot('rules') + '</div>';
    }
    return h + '</div></section>';
  }
  function html() {
    var a = S.ans;
    if (!a) return '<div class="vd-wrap"><div class="vd-inner"><div class="vd-name">' + esc(W.title) + '</div></div></div>';
    var h = '<div class="vd-wrap"><div class="vd-inner"><div class="vd-name">' + esc(W.title) + '</div>';
    if (!a.can_make && a.why_not) h += '<div class="note vd-warn">' + esc(a.why_not) + '</div>';
    if (a.running) h += '<div class="vd-banner"><span class="vd-spin"></span>' + esc(W.running + a.running.what) + '</div>';
    else if (a.last && a.last.line) h += '<div class="vd-banner' + (a.last.ok ? '' : ' vd-bad') + '">' + esc(W.lastEnded + a.last.line) + '</div>';
    h += scriptHtml(a) + filmHtml(a) + choicesHtml(a) + voiceHtml(a) + cutHtml(a) + anotherHtml(a) + rulesHtml(a);
    return h + '</div></div>';
  }

  // ---- writes ----
  function reread() { return App.get('/api/video').then(function (j) { if (S) S.ans = j; cache.ans = j; cache.at = Date.now(); }, function () { /* the watch asks again */ }); }
  function send(key, path, body, done) {
    if (S && S.busy) return;
    var mine = S;
    if (mine) { mine.busy = true; delete mine.foot[key]; }
    App.redraw();
    return App.post(path, body).then(function (r) {
      var ok = r.status >= 200 && r.status < 300;
      if (mine && S === mine) { if (!ok) mine.foot[key] = refusal(r); else if (done) done(r.body || {}); }
      return ok;
    }, function () { if (mine && S === mine) mine.foot[key] = W.unreachable; return false; })
      .then(function (ok) { if (mine) mine.busy = false; return reread().then(function () { App.redraw(); return ok; }); });
  }
  function timeNow() { var p = typeof document !== 'undefined' && document.getElementById ? document.getElementById('vd-player') : null; return p && typeof p.currentTime === 'number' ? p.currentTime : null; }
  function jump(at) {
    var p = typeof document !== 'undefined' && document.getElementById ? document.getElementById('vd-player') : null;
    if (S) S.jumped = Number(at);
    if (p) { try { p.currentTime = Number(at); if (p.scrollIntoView) p.scrollIntoView({ block: 'nearest' }); } catch (e) { /* the player is not ready */ } }
  }
  function act(n) {
    var a = n.getAttribute('data-vd'), id = n.getAttribute('data-id'), note = n.getAttribute('data-note');
    if (a === 'talk-check') return talkCheck(n);
    if (a === 'row-make') {
      if (!cache.ans || !cache.ans.can_make) return;
      App.post('/api/video/make', {}).then(function (r) { if (r.status === 202 || r.status === 200) { cache.at = 0; App.go('#/video'); } });
      return;
    }
    if (!S) return;
    var ans = S.ans || {}, off = !!ans.running || (/^(step-|another$)/.test(a) && !ans.can_make) || (a === 'step-film' && !!ans.why_not_pages);   // what a dimmed button would have been
    if (a === 'jump') { jump(n.getAttribute('data-at')); App.redraw(); return; }
    if (a === 'rules-fold') { S.rulesOpen = !S.rulesOpen; App.redraw(); return; }
    if (a === 'rule-new') { S.rule.open = true; App.redraw(); return; }
    if (a === 'approve') { S.approve = true; App.redraw(); return; }
    if (a === 'approve-no') { S.approve = false; App.redraw(); return; }
    if (off) return;
    if (a === 'approve-yes') send('script', '/api/video/script', { action: 'approve' }, function () { S.approve = false; });
    else if (a === 'line-save') send('script', '/api/video/script', { action: 'edit', id: id, words: S.edits[id] }, function () { delete S.edits[id]; });
    else if (a === 'line-drop') send('script', '/api/video/script', { action: 'drop', id: id }, function () { delete S.edits[id]; });
    else if (a === 'line-add') send('script', '/api/video/script', { action: 'add', id: id, words: W.newLine });
    else if (a === 'step-script') send('script', '/api/video/make', { step: 'script' });
    else if (a === 'step-redraft') send('script', '/api/video/make', { step: 'script', redraft: true });
    else if (a === 'step-film') send('film', '/api/video/make', S.rf.film && S.rf.film.trim() ? { step: 'film', address_base: S.rf.film.trim() } : { step: 'film' });
    else if (a === 'step-moments') send('choices', '/api/video/make', { step: 'moments' });
    else if (a === 'step-picks') send('choices', '/api/video/make', { step: 'picks' });
    else if (a === 'step-render') send('cut', '/api/video/make', { step: 'render' });
    else if (a === 'voice') {
      var p = (S.rf.voice || '').trim();
      if (!p) return;
      send('voice', '/api/video/voice', /\.[A-Za-z0-9]{2,5}$/.test(p) ? { take: p } : { clips: p });
    } else if (a === 'another') {
      var v = (S.rf.another || '').trim();
      if (!v) return;
      send('another', '/api/video/check', /^https?:\/\//i.test(v) ? { url: v } : { file: v }, function () { S.rf.another = ''; });
    } else if (a === 'note-add') {
      var at = S.noteAt.trim(), t = timeNow();
      if (!S.noteText.trim()) { S.foot.note = W.noteNeed; App.redraw(); return; }
      send('note', '/api/video/note', { at: at || fmtTime(t == null ? 0 : t), words: S.noteText.trim() }, function () { S.noteText = ''; S.noteAt = ''; });
    } else if (a === 'note-part') {
      send('note:' + note, '/api/video/notes/' + encodeURIComponent(note) + '/part', {}, function (b) { if (b.draft) App.go('#/new/suggested/' + encodeURIComponent(b.draft)); });
    } else if (a === 'keep-yes') send('note:' + note, '/api/video/keep', { note: note, yes: true });
    else if (a === 'keep-no') send('note:' + note, '/api/video/keep', { note: note, no: true });
    else if (a === 'rule-toggle') send('rules', '/api/video/rules', { action: n.getAttribute('data-on') === '1' ? 'off' : 'on', id: id });
    else if (a === 'rule-save') {
      if (!S.rule.words.trim() || !S.rule.why.trim()) return;
      send('rules', '/api/video/rules', { action: 'add', words: S.rule.words.trim(), why: S.rule.why.trim(), check: S.rule.check }, function () { S.rule = { open: false, words: '', why: '', check: 'frames' }; });
    }
  }
  function onClick(e) {
    var n = e.target && e.target.closest ? e.target.closest('[data-vd]') : null;
    if (n) act(n);
  }
  function onKey(e) {
    if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.getAttribute && e.target.getAttribute('data-vd') && e.target.getAttribute('role') === 'button') {
      if (e.preventDefault) e.preventDefault();
      act(e.target);
    }
  }
  function onInput(e) {
    var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-vf') : null;
    if (f == null || !S) return;
    var v = String(t.value == null ? '' : t.value);
    if (f.indexOf('line:') === 0) S.edits[f.slice(5)] = v;
    else if (f === 'film-address') S.rf.film = v;
    else if (f === 'voice') S.rf.voice = v;
    else if (f === 'another') S.rf.another = v;
    else if (f === 'note-at') S.noteAt = v;
    else if (f === 'note-words') S.noteText = v;
    else if (f === 'rule-words') S.rule.words = v;
    else if (f === 'rule-why') S.rule.why = v;
    else if (f === 'rule-check') S.rule.check = CHECKS.indexOf(v) >= 0 ? v : 'frames';
    App.redraw();
  }
  // the row and Talk's button are drawn inside other screens, so their clicks are heard on the page, always
  function onPageClick(e) {
    var n = e.target && e.target.closest ? e.target.closest('[data-vd="row-make"],[data-vd="talk-check"]') : null;
    if (n && !(S)) act(n);
  }
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('click', onPageClick);
    document.addEventListener('keydown', function (e) {
      if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.getAttribute && /^(row-make|talk-check)$/.test(e.target.getAttribute('data-vd') || '') && !S) { if (e.preventDefault) e.preventDefault(); act(e.target); }
    });
  }

  var def = {
    nav: 'demo',
    unknownWhenOff: true,   // with the switch off, its address opens what an unknown address opens
    topbar: function () {
      return '<div class="crumb"><span class="vd-crumb" data-go="#/demo">' + esc(W.crumbDemo) + '</span><span class="sep">›</span><span>' + esc(W.title) + '</span></div><span class="grow"></span>' + U.topRight(W.search);
    },
    mount: function (el) {
      S = fresh();
      var mine = S;
      S.watch = App.watch('/api/video', EVERY_MS, function (json) { if (S === mine) { S.ans = json; cache.ans = json; cache.at = Date.now(); } });
      S.ans = S.watch.last() || cache.ans;
      listeners = [['click', onClick], ['keydown', onKey], ['input', onInput]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
    },
    draw: function (el) {
      if (!S) return;
      var out = html();
      if (el._html === out) return;
      var wrap = el.querySelector ? el.querySelector('.vd-wrap') : null, scroll = wrap ? wrap.scrollTop : 0;
      var act0 = typeof document !== 'undefined' ? document.activeElement : null;
      var key = act0 && act0.getAttribute ? act0.getAttribute('data-vf') : null, s0, s1;
      if (key != null) { s0 = act0.selectionStart; s1 = act0.selectionEnd; }
      var player = el.querySelector ? el.querySelector('#vd-player') : null, same = player && player.getAttribute && out.indexOf('src="' + esc(player.getAttribute('src')) + '"') >= 0;
      var t0 = same ? player.currentTime : null, paused = same ? player.paused : true;
      U.setHtml(el, out);
      var again = el.querySelector ? el.querySelector('.vd-wrap') : null;
      if (again && scroll) again.scrollTop = scroll;
      if (same) { var p2 = el.querySelector('#vd-player'); if (p2) { try { p2.currentTime = t0; if (!paused) p2.play(); } catch (e2) { /* not ready */ } } }
      if (key != null && el.querySelector) {
        var inp = el.querySelector('[data-vf="' + key + '"]');
        if (inp) { inp.focus(); try { inp.setSelectionRange(s0, s1); } catch (e3) { /* not a text field */ } }
      }
    },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      if (S && S.watch) S.watch.stop();
      S = null;
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    jump: jump, words: W, fmtTime: fmtTime
  };
  Object.defineProperty(def, 'built', { get: on, enumerable: true });   // a screen whose switch is off is not built
  App.screen('video', def);
})();
