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

  var CHECK_ERROR_SHOWN_MS = 6000;   // a check's refusal or "unreachable" line stays this long
  var EVERY_MS = 3000;           // the answer is read again this often while the screen is shown
  var STEPS = ['script', 'film', 'moments', 'picks', 'voice', 'render', 'notes'];
  var CHECKS = ['frames', 'transcript', 'timing', 'eye'];

  // stand-in words (picks page): every line a person reads on this screen, the row and Talk's button
  function T7() { return !!(window.App && App.switchOn && App.switchOn('tabs_seven')); }   // with the switch on, the Pins screen is called Design (its links go to #/design)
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
    noteAt: 'Add a note at this time', noteWords: 'What should change at this moment?', noteTime: 'Time, such as 0:41',
    noteNeed: 'Write the note’s words first.',
    ruleAdd: 'Add a rule', ruleWordsLabel: 'The rule in one line', ruleWhy: 'Why it matters, in one plain line',
    ruleSave: 'Save the rule', ruleOn: 'On', ruleOff: 'Off', rulesFold: 'The rules',
    anotherPath: 'Path of a video on this laptop, or the address of a video file', anotherGo: 'Check this video',
    row: function (what, state, reason) { return what + ': ' + state + (reason ? ' (' + reason + ')' : ''); },
    started: 'Started: checking our video. It takes a few minutes.', talkWait: 'Starting the check…',
    why: 'Why: ', waiting: 'Working…', runningTag: 'Running', newLine: 'New line', crumbDemo: 'Demo', sMoments: 'Moments', sPicks: 'Picks', sNotesStep: 'Notes',
    otherVideo: 'another video', theVideo: 'the video', checkOur: 'Check our video', checkKind: 'check', search: 'Search',
    answered: function (n) { return 'The server answered ' + n + '.'; },
    readFail: function (why) { return 'The demo video could not be read: ' + why; },
    makeBroken: 'This make cannot be read: ', lineEmpty: 'A line cannot be empty: write its words, or drop the line.',
    lineLabel: function (id) { return 'Words of line ' + id; }, filmEntry: function (id) { return 'Address to film for ' + id; },
    filmSave: 'Save the address', filmFor: function (moment, sec) { return moment + ' · ' + sec + ' s'; },
    jumpTo: function (t) { return 'Play from ' + t; },
    onItsWay: 'On its way from another laptop', pinFrame: 'Pin this frame', pinWhich: function (t) { return 'Pin the frame at ' + t; }, pinned: 'Pinned frames of this cut', pinsOn: function (n) { return n + (n === 1 ? ' pin' : ' pins'); },
    pinOpen: 'Open to pin', pinNoPlayer: 'Play the cut to the frame first.'
  };
  var LABEL = { script: W.sScript, film: W.sFilm, moments: W.sMoments, picks: W.sPicks, voice: W.sVoice, render: W.sCut, notes: W.sNotesStep };

  var S = null;                  // the shown screen's state; null when it is not shown
  var listeners = null;
  var cache = { ans: null, at: 0, busy: false, err: '', making: false, makeErr: '' };   // the row's own read of GET /api/video
  var checking = {};             // Talk turns whose check was posted: id -> the answer's line

  function pinsOn() { return on() && !!(App.switchOn && App.switchOn('pins')); }   // the frames need both switches
  function on() { return !!(window.App && App.switchOn && App.switchOn('video')); }
  function fresh() {
    return { ans: null, edits: {}, approve: false, busy: false, foot: {}, rule: { open: false, words: '', why: '', check: 'frames' },
      rulesOpen: false, rf: {}, pins: null, layers: [], jumped: null, noteText: '', noteAt: '', filmEdits: {}, err: '', stopped: false };
  }
  function fmtTime(sec) {
    var t = Math.max(0, Math.round(Number(sec) || 0)), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
    return (h ? h + ':' + (m < 10 ? '0' : '') : '') + m + ':' + (s < 10 ? '0' : '') + s;
  }
  function stepOf(a, name) { return (a && a.make && a.make.steps && a.make.steps[name]) || { state: W.notStarted, reason: '' }; }
  function newestCut(a) { var c = a && a.make && a.make.cuts ? a.make.cuts : []; return c.length ? c[c.length - 1] : null; }
  function cutWords(cut) { var m = cut && /(\d+)/.exec(cut.name || ''); return m ? 'cut ' + m[1] : (cut ? cut.name : ''); }
  function checkCut(a) {   // the cut the newest check is about (matched by the make's id and the cut's name), or null (some other video)
    var cut = newestCut(a), c = a && a.check, i = c && c.input;
    return cut && i && typeof i === 'object' && a.make && i.make === a.make.id && i.cut === cut.name ? cut : null;
  }
  function checkedCut(a) { var i = a && a.check && a.check.input; return i && typeof i === 'object' && i.cut ? { name: i.cut } : null; }   // the cut a check names, whichever make it is of
  function noteBelongs(a, n, cut) {   // a team note belongs to the cut its check was of; one written with no check belongs to a cut that has no check
    if (!n.check) return !checkCut(a);
    return !!(cut && n.of && a.make && n.of.make === a.make.id && n.of.cut === cut.name);
  }
  function fileUrl(folder, name) { return '/api/video/file/' + encodeURIComponent(folder) + '/' + encodeURIComponent(name); }
  function cutNumber(cut) { var m = cut && /^cut-(\d+)\.mp4$/.exec(cut.name || ''); return m ? Number(m[1]) : null; }
  function pictureOf(id) { var l = S && S.pins && S.pins.pictures || []; for (var i = 0; i < l.length; i++) if (l[i].id === id) return l[i]; return null; }
  function pinsOf(id) { return ((S && S.pins && S.pins.pins) || []).filter(function (p) { return p.picture === id; }); }
  function framesOf(a, test) { return (a.frames || []).filter(function (f) { return test(f) && pictureOf(f.picture); }); }
  function pinnedHtml(a, cut) {   // the pinned pictures of this cut, each with its marks and its time (a button that plays from there)
    var n = cutNumber(cut), mk = a.make && a.make.id;
    var list = framesOf(a, function (f) { return f.folder === mk && f.cut === n && n != null; }).sort(function (x, y) { return Number(x.seconds) - Number(y.seconds); });
    if (!list.length) return '';
    return '<div class="vd-pf"><div class="vd-nh t2">' + esc(W.pinned) + '</div>' + list.map(function (f) {
      var count = pinsOf(f.picture).length, away = (pictureOf(f.picture) || {}).here === false;
      return '<div class="vd-pfi">' + (away ? '<div class="vd-away s12 t3">' + esc(W.onItsWay) + '</div>' : '<div class="vd-pl" data-pl="' + esc(f.picture) + '"></div>') +
        '<div class="vd-pfb">' + atHtml(Number(f.seconds) || 0, true) +
        ' <span class="t3">' + esc(W.pinsOn(count)) + '</span> <span class="vd-a vd-c" role="link" tabindex="0" data-go="' + (T7() ? '#/design' : '#/pins') + '/' + esc(encodeURIComponent(f.picture)) + '">' + esc(W.pinOpen) + '</span></div></div>';
    }).join('') + '</div>';
  }
  function layerOpts(pic) {
    var id = pic.id;
    return { picture: { hash: pic.hash, ext: pic.ext, width: pic.width, height: pic.height }, mode: 'view', selected: null,
      pins: pinsOf(id).map(function (p) { return { id: p.id, n: p.n, x: Number(p.x), y: Number(p.y), w: Number(p.w), h: Number(p.h), words: p.words, state: p.state }; }),
      onSelect: function () { App.go((T7() ? '#/design/' : '#/pins/') + encodeURIComponent(id)); } };
  }
  function mountLayers(el) {   // the pin layer draws into each placeholder the last drawing left
    (S.layers || []).forEach(function (l) { try { l.destroy(); } catch (e) { /* already gone */ } });
    S.layers = [];
    if (!pinsOn() || !App.pins || !el || !el.querySelectorAll) return;
    var nodes = el.querySelectorAll('[data-pl]');
    for (var i = 0; i < nodes.length; i++) {
      var pic = pictureOf(nodes[i].getAttribute('data-pl'));
      if (pic) S.layers.push(App.pins.layer(nodes[i], layerOpts(pic)));
    }
  }
  function refusal(r) { return (r && r.body && (r.body.reason || r.body.error)) || (r ? W.answered(r.status) : W.unreachable); }

  // ---- the Demo screen's row ----
  function loadRow(redraw) {
    var now = Date.now();
    if (cache.busy || (cache.at && now - cache.at < EVERY_MS)) return;   // a failed read sets the time too: it is asked once a period
    cache.busy = true;
    App.get('/api/video').then(function (j) { cache.ans = j; cache.err = ''; }, function (e) { cache.err = e && e.message ? String(e.message) : W.unreachable; })
      .then(function () { cache.at = Date.now(); cache.busy = false; if (redraw) redraw(); });
  }
  function rowHtml(a) {
    var h = '<div class="vd-row"><div class="vd-rh">' + esc(W.title) + '</div>';
    if (!a.make) {
      var off = !a.can_make || cache.making;
      h += '<div class="vd-rl"><span class="btn pri vd-c' + (off ? ' off" aria-disabled="true' : '') + '" role="button" tabindex="0" data-vd="row-make">' + esc(W.make) + '</span>' +
        (!a.can_make && a.why_not ? '<span class="vd-why t2">' + esc(a.why_not) + '</span>' : '') + '</div>' +
        (cache.makeErr ? '<div class="note vd-warn">' + esc(cache.makeErr) + '</div>' : '');
      return h + '</div>';
    }
    var line = '', run = a.running;
    if (a.make.error) line = W.makeBroken + a.make.error;
    else if (run) line = W.running + run.what;
    else {
      var pick = null;
      STEPS.forEach(function (n) { if (stepOf(a, n).state !== W.notStarted) pick = n; });
      line = pick ? W.row(LABEL[pick], stepOf(a, pick).state, stepOf(a, pick).reason) : W.row(W.title, W.notStarted, '');
    }
    var c = a.check;
    if (c) {
      var cut = checkedCut(a);
      line += '. ' + W.cutNotes((c.notes || []).length, cut ? cutWords(cut) : W.otherVideo, clockTime(c.at));
    }
    return h + '<div class="vd-rl"><span class="vd-line">' + esc(line) + '</span><span class="lk vd-link" role="link" tabindex="0" data-go="#/video">' +
      esc(W.open) + '</span></div></div>';
  }
  App.videoRow = function (redraw) {
    if (!on()) return '';
    loadRow(redraw);
    var warn = cache.err ? '<div class="note vd-warn">' + esc(W.readFail(cache.err)) + '</div>' : '';
    if (cache.ans && cache.ans.switch) return rowHtml(cache.ans).replace(/<\/div>$/, warn + '</div>');
    return warn ? '<div class="vd-row"><div class="vd-rh">' + esc(W.title) + '</div>' + warn + '</div>' : '';
  };

  // ---- Talk's button ----
  App.videoOffer = function (t) {
    var o = t && t.video_offer;
    if (!on() || !o || !o.make || !o.cut || t.mine === false) return '';
    var said = checking[t.id];
    if (said && said.done) return '<div class="vd-offer"><div class="t2">' + esc(said.done) + '</div></div>';
    var off = said && !said.err;
    return '<div class="vd-offer"><span class="btn sm vd-c' + (off ? ' off" aria-disabled="true' : '') + '" role="button" tabindex="0" data-vd="talk-check" data-turn="' + esc(t.id) +
      '" data-make="' + esc(o.make) + '" data-cut="' + esc(o.cut) + '">' + esc(o.line || W.checkOur) + '</span>' +
      (off ? '<div class="t2">' + esc(W.talkWait) + '</div>' : '') + (said && said.err ? '<div class="note vd-warn">' + esc(said.err) + '</div>' : '') + '</div>';
  };
  function talkCheck(n) {
    var id = n.getAttribute('data-turn');
    if (checking[id]) return;
    checking[id] = {};
    App.redraw();
    App.post('/api/video/check', { make: n.getAttribute('data-make'), cut: n.getAttribute('data-cut') }).then(function (r) {
      if (r.status === 202 || r.status === 200) checking[id] = { done: W.started };
      else { checking[id] = { err: refusal(r) }; setTimeout(function () { delete checking[id]; App.redraw(); }, CHECK_ERROR_SHOWN_MS); }
    }, function () { checking[id] = { err: W.unreachable }; setTimeout(function () { delete checking[id]; App.redraw(); }, CHECK_ERROR_SHOWN_MS); })
      .then(function () { App.redraw(); });
  }

  // ---- the screen ----
  function tagState(st, running) {
    if (running) return '<span class="tag vd-tag vd-run">' + esc(W.runningTag) + '</span>';
    var cls = st.state === 'done' ? 'go' : st.state === 'failed' ? 'stop' : st.state === 'needs a person' ? 'attn' : '';
    return '<span class="tag vd-tag' + (cls ? ' vd-' + cls : '') + '">' + esc(st.state) + '</span>';
  }
  // A button; `off` dims it (and says so to a screen reader); `need` names a typed value it waits for (ready), which a keystroke
  // re-checks in place without drawing the screen again.
  function btn(label, action, attrs, off, pri, need) {
    var dim = off || (need && !ready(need));
    return '<span class="btn vd-c' + (pri ? ' pri' : '') + (dim ? ' off" aria-disabled="true' : '') + '" role="button" tabindex="0" data-vd="' + action + '"' + (attrs || '') +
      (need ? ' data-need="' + esc(need) + '" data-hard="' + (off ? '1' : '0') + '"' : '') + '>' + esc(label) + '</span>';
  }
  function ready(need) {   // is what the button waits for typed?
    if (!S) return false;
    var k = need.split(':')[0], id = need.slice(k.length + 1), has = Object.prototype.hasOwnProperty;
    if (k === 'line') return has.call(S.edits, id) && S.edits[id].trim() !== '' && S.edits[id] !== lineWords(id);
    if (k === 'filmaddr') return has.call(S.filmEdits, id) && S.filmEdits[id].trim() !== filmAddress(id);
    if (k === 'voice') return !!(S.rf.voice || '').trim();
    if (k === 'another') return !!(S.rf.another || '').trim();
    if (k === 'rule') return !!(S.rule.words.trim() && S.rule.why.trim());
    return true;
  }
  function lineWords(id) {
    var ls = S && S.ans && S.ans.script ? S.ans.script.lines : [];
    for (var i = 0; i < ls.length; i++) if (ls[i].id === id) return ls[i].words;
    return '';
  }
  function filmAddress(id) {
    var fs = S && S.ans && S.ans.film ? S.ans.film : [];
    for (var i = 0; i < fs.length; i++) if (fs[i].id === id) return fs[i].address || '';
    return '';
  }
  function section(key, title, st, body, running) {
    return '<section class="vd-sec" data-vd-sec="' + key + '"><div class="vd-sh"><span class="vd-st">' + esc(title) + '</span>' + (st ? tagState(st, running) : '') + '</div>' +
      (st && st.reason ? '<div class="vd-reason t2">' + esc(st.reason) + '</div>' : '') + body + '</section>';
  }
  function foot(key) { return S.foot[key] ? '<div class="note vd-warn">' + esc(S.foot[key]) + '</div>' : ''; }
  function busyAll(a) { return !!(a.running || S.busy); }

  function scriptHtml(a) {
    var sc = a.script, body = '', off = busyAll(a);
    // a person admitted with GitHub confirms in the desktop app, so a plain browser cannot approve (the app's own check and line)
    var gh = !!(window.App && App.signWords && App.signWords().github);
    if (!sc || !sc.lines.length) {
      body += '<div class="t2">' + esc(W.noLines) + '</div><div class="vd-acts">' + btn(W.draft, 'step-script', '', off || !a.can_make, true) + '</div>';
    } else {
      sc.lines.forEach(function (x) {
        var text = Object.prototype.hasOwnProperty.call(S.edits, x.id) ? S.edits[x.id] : x.words;
        body += '<div class="vd-line-row"><span class="vd-ln t3">' + esc(x.id) + '</span><textarea class="vd-in" rows="2" maxlength="1000" aria-label="' + esc(W.lineLabel(x.id)) + '" data-vf="line:' + esc(x.id) + '">' + esc(text) + '</textarea>' +
          '<span class="vd-lacts">' + btn(W.saveLine, 'line-save', ' data-id="' + esc(x.id) + '"', off, false, 'line:' + x.id) + btn(W.dropLine, 'line-drop', ' data-id="' + esc(x.id) + '"', off) + '</span></div>';
      });
      body += '<div class="vd-acts">' + btn(W.addLine, 'line-add', ' data-id="' + esc(sc.lines[sc.lines.length - 1].id) + '"', off);
      if (!sc.approved) {
        if (S.approve) body += '<span class="vd-ask">' + esc(W.approveAsk) + ' ' + btn(W.approveYes, 'approve-yes', '', off, true) + ' ' + btn(W.approveNo, 'approve-no', '') + '</span>';
        else body += btn(W.approve, 'approve', '', off || gh, true);
      } else body += btn(W.redraft, 'step-redraft', '', off || !a.can_make);
      body += '</div>';
      if (gh && !sc.approved) body += '<div class="note vd-warn">' + esc(App.BROWSER_GITHUB) + '</div>';
      body += '<div class="vd-appr t2">' + esc(sc.approved ? W.approvedBy(sc.approved_by, sc.approved_at ? clockTime(sc.approved_at) : '') : W.notApproved) + '</div>';
    }
    return section('script', W.sScript, stepOf(a, 'script'), body + foot('script'), a.running && a.running.what === 'script');
  }
  function filmHtml(a) {
    var off = busyAll(a) || !a.can_make || !!a.why_not_pages, body = '', edit = busyAll(a);
    (a.film || []).forEach(function (e) {
      var v = Object.prototype.hasOwnProperty.call(S.filmEdits, e.id) ? S.filmEdits[e.id] : (e.address || '');
      body += '<div class="vd-line-row"><span class="vd-ln t3">' + esc(e.id) + '</span><span class="vd-pw t2">' + esc(W.filmFor(e.moment, e.seconds)) + '</span>' +
        '<input class="vd-in vd-one" type="text" data-vf="filmaddr:' + esc(e.id) + '" value="' + esc(v) + '" aria-label="' + esc(W.filmEntry(e.id)) + '">' +
        btn(W.filmSave, 'film-save', ' data-id="' + esc(e.id) + '"', edit, false, 'filmaddr:' + e.id) + '</div>';
    });
    body += '<div class="vd-f"><input class="vd-in vd-one" type="text" data-vf="film-address" placeholder="' + esc(W.filmAddress) + '" value="' + esc(S.rf.film || '') + '" aria-label="' + esc(W.filmAddress) + '">' +
      btn(W.filmGo, 'step-film', '', off) + '</div>' + (a.why_not_pages ? '<div class="note">' + esc(a.why_not_pages) + '</div>' : '') + foot('film');
    return section('film', W.sFilm, stepOf(a, 'film'), body, a.running && a.running.what === 'film');
  }
  function choicesHtml(a) {
    var off = busyAll(a) || !a.can_make, mk = a.make, body = '';
    var ms = stepOf(a, 'moments'), ps = stepOf(a, 'picks');
    if (ms.state !== 'done') body += '<div class="vd-acts">' + btn(W.makeMoments, 'step-moments', '', off || !(a.script && a.script.approved)) + '</div>';
    else if (mk && !mk.picks_page) body += '<div class="vd-acts">' + btn(W.makePicks, 'step-picks', '', off) + '</div>';
    if (mk && mk.picks_page) body += '<div class="vd-acts"><a class="btn pri vd-a" href="' + esc(mk.picks_page) + '" target="_blank" rel="noopener">' + esc(W.picksOpen) + '</a></div>';
    (a.moments || []).forEach(function (m) {
      body += '<div class="vd-pick' + (m.open ? ' vd-open' : '') + '"><span class="vd-ln t3">' + esc(m.id) + '</span><span class="vd-pw">' + esc(m.words || '') + '</span><span class="t2">' + esc(m.pick || W.notPicked) + '</span></div>';
    });
    return section('choices', W.sChoices, ps.state === 'not started' ? ms : ps, body + foot('choices'), a.running && /^(moments|picks)$/.test(a.running.what));
  }
  function voiceHtml(a) {
    var body = '<div class="vd-f"><input class="vd-in vd-one" type="text" data-vf="voice" placeholder="' + esc(W.voicePath) + '" value="' + esc(S.rf.voice || '') + '" aria-label="' + esc(W.voicePath) + '">' +
      btn(W.voiceGo, 'voice', '', busyAll(a), false, 'voice') + '</div><div class="note">' + esc(W.voiceHint) + '</div>' + foot('voice');
    return section('voice', W.sVoice, stepOf(a, 'voice'), body, false);
  }
  // the notes beside the player or under "Check another video": `playable` lets a time press move the cut's player
  function noteList(a, c, playable, own) {
    var items = [];
    if (c) (c.notes || []).forEach(function (n, i) { items.push({ at: Number(n.at) || 0, kind: n.by === 'helper' ? 'helper' : 'code', n: n, i: i }); });
    (a.notes || []).forEach(function (n) { if (own(n)) items.push({ at: Number(n.at) || 0, kind: 'team', n: n }); });
    items.sort(function (x, y) { return x.at - y.at; });
    var h = '', teams = items.filter(function (it) { return it.kind === 'team'; }).length;
    if (c) h += '<div class="vd-nh t2">' + esc(W.cutNotes((c.notes || []).length, checkedCut(a) ? cutWords(checkedCut(a)) : String((c.input && c.input.name) || W.theVideo), clockTime(c.at))) + '</div>';
    if (c && !(c.notes || []).length && !teams) h += '<div class="t2">' + esc(W.noNotes) + '</div>';
    items.forEach(function (it) { h += it.kind === 'team' ? teamNoteHtml(a, it.n, playable) : checkNoteHtml(a, c, it.n, it.i, playable); });
    if (c && (c.for_a_person || []).length) {
      h += '<div class="vd-fp"><div class="vd-nh t2">' + esc(W.forPerson) + '</div>' + c.for_a_person.map(function (r) { return '<div class="vd-fpr">' + esc(r.words) + '</div>'; }).join('') + '</div>';
    }
    return '<div class="vd-notes" data-playable="' + (playable ? '1' : '0') + '">' + h + '</div>';
  }
  function atHtml(at, playable) {   // the time of a note: a button that plays from there, or plain text where there is no player
    return playable ? '<span class="vd-at vd-c" role="button" tabindex="0" data-vd="jump" data-at="' + esc(at) + '" aria-label="' + esc(W.jumpTo(fmtTime(at))) + '">' + esc(fmtTime(at)) + '</span>'
      : '<span class="vd-at">' + esc(fmtTime(at)) + '</span>';
  }
  function checkNoteHtml(a, c, n, i, playable) {
    var off = busyAll(a), id = n.id || (c.id + ':' + i);
    var pic = n.frame ? '<img class="vd-frame" alt="" loading="lazy" src="' + esc(fileUrl(c.id, n.frame)) + '">' : '', pinBtn = '', hit;
    if (pinsOn() && n.frame) {   // a frame that was pinned shows its marks; any frame can be pinned
      hit = framesOf(a, function (f) { return f.folder === c.id && f.name === n.frame; })[0];
      if (hit && (pictureOf(hit.picture) || {}).here === false) pic = '<div class="vd-frame vd-away s12 t3">' + esc(W.onItsWay) + '</div>';
      else if (hit) pic = '<div class="vd-frame vd-pl" data-pl="' + esc(hit.picture) + '"></div>';
      pinBtn = btn(W.pinFrame, 'pin-note', ' data-folder="' + esc(c.id) + '" data-name="' + esc(n.frame) + '" data-at="' + esc(Number(n.at) || 0) + '" data-key="' + esc(id) + '"', S.busy);
    }
    return '<div class="vd-note">' + atHtml(n.at, playable) + pic +
      '<div class="vd-nb"><div class="vd-says">' + esc(n.says || '') + '</div><div class="vd-rule t2">' + esc(n.words || '') + '</div>' +
      (n.evidence ? '<div class="vd-ev t3">' + esc(n.evidence) + '</div>' : '') + '<div class="vd-by t3">' + esc(n.by === 'helper' ? W.byHelper : W.byCode) + '</div>' +
      '<div class="vd-acts">' + btn(W.keepPart, 'note-part', ' data-note="' + esc(id) + '"', off) + pinBtn + '</div>' + foot('note:' + id) + foot('pin:' + id) + '</div></div>';
  }
  function teamNoteHtml(a, n, playable) {
    var off = busyAll(a), p = n.proposed, asked = n.kept === true || n.kept === false;
    var h = '<div class="vd-note vd-team">' + atHtml(n.at, playable) + '<div class="vd-nb">' +
      '<div class="vd-says">' + esc(n.words || '') + '</div><div class="vd-by t3">' + esc(W.byTeam) + (n.by ? ': ' + esc(n.by) : '') + '</div>';
    h += '<div class="vd-acts">' + btn(W.keepPart, 'note-part', ' data-note="' + esc(n.id) + '"', off);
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
    var mine = checkCut(a);
    if (cut) {
      body += '<div class="vd-cut"><video id="vd-player" class="vd-video" controls preload="metadata" src="' + esc(cut.url) + '"></video></div>';
      if (pinsOn()) body += '<div class="vd-acts">' + btn(W.pinFrame, 'pin-frame', '', S.busy || cutNumber(cut) == null) + '</div>' + foot('pin') + pinnedHtml(a, cut);
      body += '<div class="vd-nf"><input class="vd-in vd-time" type="text" data-vf="note-at" placeholder="' + esc(W.noteTime) + '" value="' + esc(S.noteAt) + '" aria-label="' + esc(W.noteTime) + '">' +
        '<input class="vd-in vd-one" type="text" data-vf="note-words" placeholder="' + esc(W.noteWords) + '" value="' + esc(S.noteText) + '" aria-label="' + esc(W.noteWords) + '">' +
        btn(W.noteAt, 'note-add', '', S.busy) + '</div>' + foot('note');
    } else body += '<div class="t2">' + esc(W.noCut) + '</div>';
    if (cut && (mine || (a.notes || []).some(function (n) { return noteBelongs(a, n, cut); }))) {
      body += noteList(a, mine ? a.check : null, true, function (n) { return noteBelongs(a, n, cut); });
    }
    return section('cut', W.sCut, stepOf(a, 'render'), body + foot('cut'), a.running && a.running.what === 'render');
  }
  function anotherHtml(a) {
    var body = '<div class="vd-f"><input class="vd-in vd-one" type="text" data-vf="another" placeholder="' + esc(W.anotherPath) + '" value="' + esc(S.rf.another || '') + '" aria-label="' + esc(W.anotherPath) + '">' +
      btn(W.anotherGo, 'another', '', busyAll(a) || !a.can_make, false, 'another') + '</div>' + foot('another');
    if (a.check && !checkCut(a)) body += noteList(a, a.check, false, function (n) { return n.check === a.check.id; });
    return section('another', W.sAnother, null, body, a.running && a.running.what === 'check');
  }
  function rulesHtml(a) {
    var open = S.rulesOpen, rules = a.rules || [];
    var h = '<section class="vd-sec"><div class="vd-fold' + (open ? ' vd-on' : '') + '"><div class="vd-fh vd-c" data-vd="rules-fold" role="button" tabindex="0" aria-expanded="' + (open ? 'true' : 'false') + '"><span class="vd-chev"></span>' +
      esc(W.rulesFold) + ' <span class="t3">' + rules.length + '</span></div>';
    if (open) {
      h += '<div class="vd-fb">';
      rules.forEach(function (r) {
        h += '<div class="vd-rule-row' + (r.on ? '' : ' vd-offrule') + '"><span class="vd-ln t3">' + esc(r.id) + '</span><div class="vd-rw"><div>' + esc(r.words) + '</div><div class="t3">' +
          esc(r.check + ' · ' + r.source + (r.evidence ? ' · ' + r.evidence : '')) + '</div></div>' +
          '<span class="btn sm vd-c" role="button" tabindex="0" data-vd="rule-toggle" data-id="' + esc(r.id) + '" data-on="' + (r.on ? '1' : '0') + '" aria-pressed="' + (r.on ? 'true' : 'false') + '">' + esc(r.on ? W.ruleOn : W.ruleOff) + '</span></div>';
      });
      if (S.rule.open) {
        h += '<div class="vd-rf"><input class="vd-in vd-one" type="text" data-vf="rule-words" placeholder="' + esc(W.ruleWordsLabel) + '" value="' + esc(S.rule.words) + '" aria-label="' + esc(W.ruleWordsLabel) + '">' +
          '<input class="vd-in vd-one" type="text" data-vf="rule-why" placeholder="' + esc(W.ruleWhy) + '" value="' + esc(S.rule.why) + '" aria-label="' + esc(W.ruleWhy) + '">' +
          '<select class="vd-in vd-sel" data-vf="rule-check" aria-label="' + esc(W.checkKind) + '">' + CHECKS.map(function (c) { return '<option' + (c === S.rule.check ? ' selected' : '') + '>' + c + '</option>'; }).join('') + '</select>' +
          btn(W.ruleSave, 'rule-save', '', S.busy, true, 'rule') + '</div>';
      } else h += '<div class="vd-acts">' + btn(W.ruleAdd, 'rule-new', '') + '</div>';
      h += foot('rules') + '</div>';
    }
    return h + '</div></section>';
  }
  function html() {
    var a = S.ans, head = '<div class="vd-wrap"><div class="vd-inner"><div class="vd-name">' + esc(W.title) + '</div>';
    var h = head + (S.err ? '<div class="note vd-warn">' + esc(W.readFail(S.err)) + '</div>' : '');
    if (!a) return h + '</div></div>';
    if (!a.can_make && a.why_not) h += '<div class="note vd-warn">' + esc(a.why_not) + '</div>';
    if (a.make && a.make.error) h += '<div class="vd-banner vd-bad">' + esc(W.makeBroken + a.make.error) + '</div>';
    if (a.running) h += '<div class="vd-banner"><span class="vd-spin"></span>' + esc(W.running + a.running.what) + '</div>';
    else if (a.last && a.last.line) h += '<div class="vd-banner' + (a.last.ok ? '' : ' vd-bad') + '">' + esc(W.lastEnded + a.last.line) + '</div>';
    h += scriptHtml(a) + filmHtml(a) + choicesHtml(a) + voiceHtml(a) + cutHtml(a) + anotherHtml(a) + rulesHtml(a);
    return h + '</div></div>';
  }

  // ---- reading ----
  function readPins(mine) {   // the pictures and pins, asked only while both switches are on
    if (!pinsOn()) return Promise.resolve();
    return App.get('/api/pins').then(function (j) { if (S === mine) mine.pins = j; }, function () { /* the pins stay as they were */ });
  }
  function poll(mine) {   // the screen's own read: a failure is told once and asked again only a period later
    if (mine.stopped) return;
    App.get('/api/video').then(function (json) { if (S === mine) { mine.ans = json; mine.err = ''; cache.ans = json; cache.err = ''; cache.at = Date.now(); } },
      function (e) { if (S === mine) mine.err = e && e.message ? String(e.message) : W.unreachable; })
      .then(function () { return readPins(mine); })
      .then(function () { if (S === mine) App.redraw(); if (!mine.stopped) setTimeout(function () { poll(mine); }, EVERY_MS); });
  }
  function reread() {
    return App.get('/api/video').then(function (j) { if (S) { S.ans = j; S.err = ''; } cache.ans = j; cache.err = ''; cache.at = Date.now(); }, function (e) { if (S) S.err = e && e.message ? String(e.message) : W.unreachable; })
      .then(function () { return S ? readPins(S) : null; });
  }

  // ---- writes ----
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
  function player() { return typeof document !== 'undefined' && document.getElementById ? document.getElementById('vd-player') : null; }
  function timeNow() { var p = player(); return p && typeof p.currentTime === 'number' ? p.currentTime : null; }
  function jump(at) {
    var p = player();
    if (S) S.jumped = Number(at);
    if (p) { try { p.currentTime = Number(at); if (p.scrollIntoView) p.scrollIntoView({ block: 'nearest' }); } catch (e) { /* the player is not ready */ } }
  }
  function startMake(n) {
    if (!cache.ans || !cache.ans.can_make || cache.making) return;
    cache.making = true; cache.makeErr = '';
    App.redraw();
    App.post('/api/video/make', {}).then(function (r) {
      cache.making = false;
      if (r.status === 202 || r.status === 200) { cache.at = 0; App.go('#/video'); } else { cache.makeErr = refusal(r); App.redraw(); }
    }, function () { cache.making = false; cache.makeErr = W.unreachable; App.redraw(); });
  }
  // "Pin this frame": the cut's frame at the player's time, or a check note's own frame; the picture opens on the Pins screen
  function pinFrame(n) {
    if (!S || S.busy || !pinsOn()) return;
    var a = n.getAttribute('data-vd'), ans = S.ans || {}, body, key;
    if (a === 'pin-note') {
      key = 'pin:' + n.getAttribute('data-key');
      body = { folder: n.getAttribute('data-folder'), name: n.getAttribute('data-name'), seconds: Number(n.getAttribute('data-at')) || 0 };
    } else {
      var t = timeNow(), cut = newestCut(ans);
      key = 'pin';
      if (t == null) { S.foot.pin = W.pinNoPlayer; App.redraw(); return; }
      body = { folder: ans.make && ans.make.id, cut: cutNumber(cut), seconds: t };
    }
    send(key, '/api/video/frame', body, function (b) { if (b && b.picture) App.go((T7() ? '#/design/' : '#/pins/') + encodeURIComponent(b.picture)); });
  }
  function act(n) {
    var a = n.getAttribute('data-vd'), id = n.getAttribute('data-id'), note = n.getAttribute('data-note');
    if (a === 'talk-check') return talkCheck(n);
    if (a === 'row-make') return startMake(n);
    if (!S) return;
    var ans = S.ans || {}, off = !!ans.running || (/^(step-|another$)/.test(a) && !ans.can_make) || (a === 'step-film' && !!ans.why_not_pages);   // what a dimmed button would have been
    if (a === 'jump') { jump(n.getAttribute('data-at')); return; }
    if (a === 'rules-fold') { S.rulesOpen = !S.rulesOpen; App.redraw(); return; }
    if (a === 'rule-new') { S.rule.open = true; App.redraw(); return; }
    if (a === 'approve') { S.approve = true; App.redraw(); return; }
    if (a === 'approve-no') { S.approve = false; App.redraw(); return; }
    if (a === 'pin-frame' || a === 'pin-note') return pinFrame(n);
    if (off || S.busy) return;
    if (a === 'approve-yes') send('script', '/api/video/script', { action: 'approve' }, function () { S.approve = false; });
    else if (a === 'line-save') {
      var words = S.edits[id];
      if (words == null || words === lineWords(id)) return;
      if (!words.trim()) { S.foot.script = W.lineEmpty; App.redraw(); return; }
      send('script', '/api/video/script', { action: 'edit', id: id, words: words }, function () { delete S.edits[id]; });
    } else if (a === 'line-drop') send('script', '/api/video/script', { action: 'drop', id: id }, function () { delete S.edits[id]; });
    else if (a === 'line-add') send('script', '/api/video/script', { action: 'add', id: id, words: W.newLine });
    else if (a === 'step-script') send('script', '/api/video/make', { step: 'script' });
    else if (a === 'step-redraft') send('script', '/api/video/make', { step: 'script', redraft: true });
    else if (a === 'film-save') {
      if (!ready('filmaddr:' + id)) return;
      send('film', '/api/video/film', { id: id, address: S.filmEdits[id].trim() }, function () { delete S.filmEdits[id]; });
    } else if (a === 'step-film') send('film', '/api/video/make', S.rf.film && S.rf.film.trim() ? { step: 'film', address_base: S.rf.film.trim() } : { step: 'film' });
    else if (a === 'step-moments') send('choices', '/api/video/make', { step: 'moments' });
    else if (a === 'step-picks') send('choices', '/api/video/make', { step: 'picks' });
    else if (a === 'step-render') send('cut', '/api/video/make', { step: 'render' });
    else if (a === 'voice') {
      var p = (S.rf.voice || '').trim();
      if (!p) return;
      send('voice', '/api/video/voice', { path: p });   // the server looks whether it is a file or a folder
    } else if (a === 'another') {
      var v = (S.rf.another || '').trim();
      if (!v) return;
      send('another', '/api/video/check', /^https?:\/\//i.test(v) ? { url: v } : { file: v }, function () { S.rf.another = ''; });
    } else if (a === 'note-add') {
      var at = S.noteAt.trim(), t = timeNow(), body = { at: at || fmtTime(t == null ? 0 : t), words: S.noteText.trim() }, mine = checkCut(ans);
      if (!S.noteText.trim()) { S.foot.note = W.noteNeed; App.redraw(); return; }
      if (mine) body.check = ans.check.id;   // the note belongs to this cut's check
      send('note', '/api/video/note', body, function () { S.noteText = ''; S.noteAt = ''; });
    } else if (a === 'note-part') {
      send('note:' + note, '/api/video/notes/' + encodeURIComponent(note) + '/part', {}, function (b) { if (b.draft) App.go(App.changeHref('/suggested/' + encodeURIComponent(b.draft))); });
    } else if (a === 'keep-yes') send('note:' + note, '/api/video/keep', { note: note, yes: true });
    else if (a === 'keep-no') send('note:' + note, '/api/video/keep', { note: note, no: true });
    else if (a === 'rule-toggle') send('rules', '/api/video/rules', { action: n.getAttribute('data-on') === '1' ? 'off' : 'on', id: id });
    else if (a === 'rule-save') {
      if (!ready('rule')) return;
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
  // A keystroke only keeps the typed value in state and re-checks the buttons that wait for it, in place: the screen is not
  // drawn again, so a cut that is playing is never touched by typing.
  function dimButtons() {
    if (typeof document === 'undefined' || !document.querySelectorAll) return;
    var list = document.querySelectorAll('[data-need]');
    for (var i = 0; i < list.length; i++) {
      var b = list[i], off = b.getAttribute('data-hard') === '1' || !ready(b.getAttribute('data-need'));
      if (b.classList) b.classList.toggle('off', off);
      if (off) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled');
    }
  }
  function onInput(e) {
    var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-vf') : null;
    if (f == null || !S) return;
    var v = String(t.value == null ? '' : t.value);
    if (f.indexOf('line:') === 0) S.edits[f.slice(5)] = v;
    else if (f.indexOf('filmaddr:') === 0) S.filmEdits[f.slice(9)] = v;
    else if (f === 'film-address') S.rf.film = v;
    else if (f === 'voice') S.rf.voice = v;
    else if (f === 'another') S.rf.another = v;
    else if (f === 'note-at') S.noteAt = v;
    else if (f === 'note-words') S.noteText = v;
    else if (f === 'rule-words') S.rule.words = v;
    else if (f === 'rule-why') S.rule.why = v;
    else if (f === 'rule-check') S.rule.check = CHECKS.indexOf(v) >= 0 ? v : 'frames';
    dimButtons();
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

  function t7() { return !!(App.switchOn && App.switchOn('tabs_seven')); }
  var def = {
    get nav() { return t7() ? 'event' : 'demo'; },   // with tabs_seven on, Demo's content is a section of Event
    unknownWhenOff: true,   // with the switch off, its address opens what an unknown address opens
    topbar: function () {
      return '<div class="crumb"><span class="vd-crumb vd-c" role="link" tabindex="0" data-go="#/demo">' + esc(t7() ? 'Event' : W.crumbDemo) + '</span><span class="sep">›</span><span>' + esc(W.title) + '</span></div><span class="grow"></span>' + U.topRight(W.search);
    },
    mount: function (el) {
      S = fresh();
      S.ans = cache.ans;
      listeners = [['click', onClick], ['keydown', onKey], ['input', onInput]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
      poll(S);
    },
    draw: function (el) {
      if (!S) return;
      var out = html();
      if (el._html === out) return;
      var wrap = el.querySelector ? el.querySelector('.vd-wrap') : null, scroll = wrap ? wrap.scrollTop : 0;
      var act0 = typeof document !== 'undefined' ? document.activeElement : null;
      var key = act0 && act0.getAttribute ? act0.getAttribute('data-vf') : null, s0, s1;
      if (key != null) { s0 = act0.selectionStart; s1 = act0.selectionEnd; }
      var old = el.querySelector ? el.querySelector('#vd-player') : null, same = old && old.getAttribute && out.indexOf('src="' + esc(old.getAttribute('src')) + '"') >= 0;
      var t0 = same ? old.currentTime : null, paused = same ? old.paused : true;
      (S.layers || []).forEach(function (l) { try { l.destroy(); } catch (e4) { /* already gone */ } });
      S.layers = [];
      U.setHtml(el, out);
      mountLayers(el);
      var again = el.querySelector ? el.querySelector('.vd-wrap') : null;
      if (again && scroll) again.scrollTop = scroll;
      if (same) {   // the same cut: the playing element itself is put back, so a redraw never restarts it
        var fresh2 = el.querySelector('#vd-player');
        if (fresh2 && fresh2.parentNode && fresh2.parentNode.replaceChild && old.nodeType) fresh2.parentNode.replaceChild(old, fresh2);
        else if (fresh2) { try { fresh2.currentTime = t0; if (!paused) fresh2.play(); } catch (e2) { /* not ready */ } }
      }
      if (key != null && el.querySelector) {
        var inp = el.querySelector('[data-vf="' + key + '"]');
        if (inp) { inp.focus(); try { inp.setSelectionRange(s0, s1); } catch (e3) { /* not a text field */ } }
      }
    },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      if (S) { (S.layers || []).forEach(function (l) { try { l.destroy(); } catch (e5) { /* already gone */ } }); S.stopped = true; }
      S = null;
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    jump: jump, words: W, fmtTime: fmtTime, mountLayers: function (el) { if (S) mountLayers(el); }
  };
  Object.defineProperty(def, 'built', { get: on, enumerable: true });   // a screen whose switch is off is not built
  App.screen('video', def);
})();
