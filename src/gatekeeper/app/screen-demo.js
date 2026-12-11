// The Demo screen (docs/demo-check.md, "The Demo screen"): "Can we demo right now?". It shows the team's
// demo steps in order with the state of each, the hours left to the deadline a person set, lets a person
// sign "I ran it and it worked" for a step and write the steps, both with their passkey. It reads
// GET /api/demo and writes through POST /api/demo/runs and /api/demo/drafts, then App.signDraft.
// Everything shown comes from the answer; text from the graph is set as text, never as markup.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON, plural = U.plural, personName = U.personName, clockTime = U.clockTime;

  var EVERY_MS = 3000;           // the demo answer is read again this often while the screen is shown
  var MAX_STEPS = 30, MAX_PARTS = 10, MAX_TEXT = 2000;   // the limits docs/demo.md gives a list of steps
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var SPIN = '<svg class="ico dm-spin" width="14" height="14" viewBox="0 0 14 14" fill="none"><circle cx="7" cy="7" r="5" stroke="currentColor" ' +
    'stroke-opacity=".25" stroke-width="1.6"/><path d="M7 2a5 5 0 0 1 5 5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';

  var S = null;          // the shown screen's state; null when it is not shown
  var listeners = null;

  function fresh() {
    return { ans: null, loaded: false, idea: null, watch: null, ctx: null, mode: 'read',
      section: false, run: null, ed: null, pins: null, pinsWatch: null, layers: {}, cap: null, seeOpen: false, workedOpen: false, open: {}, outOpen: {}, nextKey: 1 };
  }

  // ---- small helpers ----
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function when(iso) {   // "28 Nov, 11:20" in the browser's own time zone
    var t = Date.parse(iso);
    if (isNaN(t)) return '';
    var d = new Date(t);
    return d.getDate() + ' ' + MONTHS[d.getMonth()] + ', ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function oneLine(t) { return String(t == null ? '' : t).replace(/[\u0000-\u001f\u007f]+/g, ' '); }
  function quoted(part) { return '“' + esc(part && part.title != null ? part.title : (part && part.id) || '') + '”'; }
  function nameList(parts) { return parts.map(quoted).join(', '); }
  function refusal(r) {   // a server refusal as one plain line
    var b = r && r.body;
    if (b && (b.reason || b.headline)) return String(b.reason || b.headline);
    return 'The server answered ' + (r ? r.status : 'nothing') + '.';
  }
  function demo() { return S && S.ans && S.ans.demo ? S.ans.demo : null; }
  function testsOn() { var d = demo(); return !!(d && d.tests && d.tests.on); }   // the switch demo_tests: the answer's demo has a tests part
  function deadline() {   // with a demo, the demo's own line (it counts the demo's deadline); without one, GET /api/demo's top-level line (the event's or none)
    var a = S && S.ans;
    return a ? (a.demo && a.demo.deadline) || a.deadline || null : null;
  }
  function signer() { return (S && S.ans && S.ans.person) || (S && S.ctx && S.ctx.person) || null; }
  function liveParts() { return (S && S.ans && S.ans.parts) || []; }
  function titleOf(id) {
    var out = null;
    liveParts().forEach(function (p) { if (p.id === id) out = p.title; });
    var d = demo();
    if (out == null && d) d.steps.forEach(function (st) { (st.parts || []).forEach(function (p) { if (p.id === id) out = p.title; }); });
    return out == null ? id : out;
  }
  function isLive(id) { return liveParts().some(function (p) { return p.id === id; }); }
  function versionLink(version) {   // "v2" as a link to the change's page, else "a change"
    var n = version && S && S.ctx ? U.versionNumber(S.ctx.versions, version) : null;
    return n == null ? 'a change' : '<span class="lk dm-link" data-go="#/change/' + encodeURIComponent(version) + '">v' + n + '</span>';
  }

  // ---- the answer, in words ----
  // The one deadline line, in the server's own words, so this screen and Product say the same thing.
  function deadlineLine(dl) {
    if (!dl) return '';
    return esc(dl.line || 'No deadline is set.');
  }
  function eventDeadline() { var dl = deadline(); return !!(dl && dl.source === 'event'); }

  var SOURCE = { 'the change log': 'from the change log',
    "on this laptop, by the file's modification time": "from this laptop's files, by each file's modification time" };
  function sourceOf(text) { return Object.prototype.hasOwnProperty.call(SOURCE, text) ? SOURCE[text] : String(text || ''); }

  // Why a step is broken, one reason: which part, which cut part, who cut it and when.
  function reasonLine(r) {
    var culprit = r.culprit || r.needed || r.within || r.part;
    var lead = r.within ? quoted(r.within) + ', inside its part ' + quoted(r.part) : 'its part ' + quoted(r.part);
    var via = r.via && r.via.length ? ' (through ' + nameList(r.via) + ')' : '';
    var text;
    if (r.needed) text = 'The step shows ' + lead + ', which needs ' + quoted(r.needed) + via + '. ';
    else text = 'The step shows ' + lead + '. ';
    var cut = r.cut_part;
    if (cut && r.nested) text += quoted(cut) + ' was cut, and ' + quoted(culprit) + ' is nested under it';
    else if (cut) text += quoted(culprit) + ' was cut';
    else text += quoted(culprit) + ' is no longer in the product';
    if (cut && r.version) {
      text += ', by ' + esc(personName(r.version.signer) || 'someone') + (r.version.at ? ' at ' + esc(when(r.version.at)) : '') +
        ' in ' + versionLink(r.version.id);
    }
    return text + '.';
  }

  function changeLine(c) {
    var NOT_READ = '(name not read yet)';   // a name neither the graph nor the change log had: never the id
    var by = c.who ? 'by ' + esc(c.agent_name || NOT_READ) : 'by no recorded agent (no TOOK link says who took it; it was recorded through this copy’s helper identity ' +
      esc(c.recorded_through || '?') + ')';
    var at = c.at ? ' at ' + esc(when(c.at)) : '';
    var who = esc(personName(c.who) || 'someone');
    switch (c.kind) {
      case 'new work': return 'New work ' + quoted({ title: c.work_title || NOT_READ }) + ' on ' + quoted(c.part) + ', taken ' + by + at + '.';
      case 'new file': return 'A file touched for the first time, ' + esc(c.file || NOT_READ) + ', in work ' + quoted({ title: c.work_title || NOT_READ }) + ', ' + by + at + '.';
      case 'part dropped': return who + ' dropped ' + quoted(c.part) + (c.nested && c.cut_part ? ' (nested under ' + quoted(c.cut_part) + ', which was dropped)' : '') +
        ' in ' + versionLink(c.version) + at + '.';
      case 'part added': return who + ' added ' + quoted(c.part) + (c.parent ? ' under ' + quoted(c.parent) : '') + ' in ' + versionLink(c.version) + at + '.';
      case 'need added': return who + ' made ' + quoted(c.part) + ' need ' + quoted(c.needed) + ' in ' + versionLink(c.version) + at + '.';
      case 'file changed on this laptop': return 'The file ' + esc(c.file || '') + ' was changed on this laptop' + (c.folder ? ' in ' + esc(c.folder) : '') + at + (c.run_at ? ', after the run at ' + esc(when(c.run_at)) : ', after the run') + '.';
      default: return esc(c.what || c.kind || '') + (c.at ? ' (' + esc(when(c.at)) + ')' : '');
    }
  }

  // ---- the four states (and, with the switch demo_tests on, a fifth) ----
  var TEST_FAILED = 'broken (test failed)';
  var NO_TEST = 'No test result yet.';
  function isBroken(st) { return st.state === 'broken by a cut' || st.state === TEST_FAILED; }
  var STATE_LABELS = {   // the one place the states' words are written; Product's layout reads them through App.demoStateLabel
    'broken by a cut': 'Broken by a cut',
    'broken (test failed)': 'Broken (test failed)',
    'run it again': 'Run it again',
    'never run': 'Never run',
    'worked': 'Worked'
  };
  var PILL_LOOK = {   // the pill's and the dot's classes for each state
    'broken by a cut': ['pill dm-st', 'dot stop'],
    'broken (test failed)': ['pill dm-st dm-tf', 'dot stop dm-sq'],   // a square red mark; the pill itself is the others'
    'run it again': ['pill attn dm-st', 'dot hollow attn'],
    'never run': ['pill soon dm-st', 'dot hollow'],
    'worked': ['pill dm-st', 'dot go']
  };
  var PILLS = {};
  Object.keys(STATE_LABELS).forEach(function (k) {
    PILLS[k] = '<span class="' + PILL_LOOK[k][0] + '"><span class="' + PILL_LOOK[k][1] + '"></span>' + STATE_LABELS[k] + '</span>';
  });
  App.demoStateLabel = function (state) {   // the label for a state; a state not in the table comes back as it is
    return Object.prototype.hasOwnProperty.call(STATE_LABELS, state) ? STATE_LABELS[state] : state;
  };

  function partsHtml(parts) {
    if (!parts || !parts.length) return '';
    return '<div class="dm-parts">' + parts.map(function (p) {
      var t = p.title != null ? p.title : p.id;
      return '<span class="tag dm-part" title="' + esc(t) + '"><span class="trunc">' + esc(t) + '</span></span>';
    }).join('') + '</div>';
  }

  function stepDetail(st) {
    var h = '';
    if (st.state === 'broken by a cut') {
      (st.reasons || []).forEach(function (r) { h += '<div class="dm-det">' + reasonLine(r) + '</div>'; });
    } else if (st.state === TEST_FAILED) {
      h += '<div class="dm-det">The step’s newest test did not pass, so it counts as broken until a test passes.</div>';
    } else if (st.state === 'never run') {
      h += '<div class="dm-det">Nobody has confirmed that this step ran and worked.</div>';
    } else if (st.state === 'worked') {
      var run = st.run || {};
      h += '<div class="dm-det">Confirmed as worked by <b>' + esc(personName(run.who) || 'someone') + '</b>' + (run.at ? ' at ' + esc(when(run.at)) : '') + '.</div>';
    } else if (st.state === 'run it again') {
      var r = st.run || {};
      h += '<div class="dm-det">Last confirmed as worked by <b>' + esc(personName(r.who) || 'someone') + '</b>' + (r.at ? ' at ' + esc(when(r.at)) : '') +
        '. Since then:</div><div class="dm-chs">';
      (st.changes || []).forEach(function (c) {
        h += '<div class="dm-li"><span class="tk"><i></i></span><span class="dm-lt">' + changeLine(c) +
          ' <span class="t3">(' + esc(sourceOf(c.source)) + ')</span></span></div>';
      });
      h += '</div>';
    }
    if (st.files_missing && st.files_missing.length) {
      h += '<div class="dm-det t3">Recorded files that are in none of the project\'s working folders: ' + st.files_missing.map(esc).join(', ') + '.</div>';
    }
    return h;
  }

  // ---- the tests (docs/demo-check.md, "Test results"): every string is from another laptop's record, so it is set as text ----
  function versionWord(version) {   // "version v2" as a link to the change's page, else "a change"
    var l = versionLink(version);
    return l === 'a change' ? l : 'version ' + l;
  }
  function testAgainLine(r) {   // one reason to test again, in the words of `python -m gatekeeper demo` (with "confirmed", never "signed")
    var by = ' (confirmed by ' + esc(personName(r.who) || 'someone') + (clock(r.at) ? ' at ' + esc(clock(r.at)) : '') + ')';
    switch (r.kind) {
      case 'work landed': return 'work landed in commit ' + esc(String(r.commit_to || '').slice(0, 7)) + ': ' + (r.files || []).map(esc).join(', ') + '.';
      case 'no record': return 'the result’s own record is not in this copy’s change log, so what changed since cannot be told.';
      case 'part dropped': return versionWord(r.version) + ' dropped ' + quoted(r.part) + by + '.';
      case 'part added': return versionWord(r.version) + ' added ' + quoted(r.part) + ' under ' + quoted(r.parent) + by + '.';
      case 'need added': return versionWord(r.version) + ' added a need: ' + quoted(r.part) + ' needs ' + quoted(r.needed) + by + '.';
      default: return esc(r.what || r.kind || '') + '.';
    }
  }
  function testHtml(st) {   // under an opened step: its test line, one line for each reason to test again, and its output one click away
    var t = st.test, h = '<div class="dm-tst">';
    if (!t) return h + '<div class="dm-det dm-tl">' + esc(NO_TEST) + '</div></div>';
    h += '<div class="dm-det dm-tl">' + esc(t.line) + '</div>';
    (st.test_again || []).forEach(function (r) { h += '<div class="dm-det dm-ta">To test again: ' + testAgainLine(r) + '</div>'; });
    var open = !!S.outOpen[st.id], out = t.output == null ? '' : String(t.output);
    if (out === '') return h + '<div class="dm-det t3">The test printed no output.</div></div>';
    h += '<div class="dm-det"><span class="lk dm-link" data-dm="out-toggle" data-id="' + esc(st.id) + '" role="button" tabindex="0" aria-expanded="' + (open ? 'true' : 'false') + '">' +
      (open ? 'Hide the test’s output' : 'Show the test’s output') + '</span></div>';
    if (open) h += '<pre class="dm-code dm-out">' + esc(out) + '</pre>';
    return h + '</div>';
  }

  function runPanel(st) {
    var r = S.run;
    if (!r || r.step !== st.id) return '';
    var h = '<div class="dm-run">';
    if (r.passkey) {
      var w = App.signWords();
      h += '<div class="s12 t2">' + esc(w.none) + (w.desktop || w.github ? ' This step stays as it is.' : ' Make one in ' + App.changeIn() + '; this step stays as it is. <span class="lk dm-link" data-go="' + App.changeHref('') + '">Open ' + App.changeIn() + '</span>') + '</div>' +   // stand-in words (picks page)
        '<div class="acts"><span class="btn sm ghost" data-dm="run-cancel" role="button" tabindex="0">Close</span></div>';
    } else if (r.done) {
      h += '<div class="acts"><span class="dot go"></span><span class="s12 t2">Confirmed. This step shows Worked after the next read, in a few seconds.</span>' +
        '<span class="grow"></span><span class="btn sm ghost" data-dm="run-cancel" role="button" tabindex="0">Close</span></div>';
    } else if (r.draft) {
      var p = parseRun(r.draft.statement, st);
      h += '<div class="s12 t2">' + esc(App.signWords().will) + '.</div>';
      if (p.ok) {
        h += '<div class="dm-says"><b>' + esc(personName(p.person)) + '</b> says: “' + esc(st.text) + '” was run and it worked.</div>';
      }
      h += '<div class="dm-code">' + esc(r.draft.statement) + '</div>';
      if (r.error) h += '<div class="note dm-warn">' + esc(r.error) + '</div>';
      if (!p.ok) h += '<div class="note dm-warn">' + esc(p.why) + '</div>';
      h += '<div class="acts"><span class="btn sm pri' + (r.working || !p.ok ? ' off' : '') + '" data-dm="run-sign" role="button" tabindex="0"' + (r.working || !p.ok ? ' aria-disabled="true"' : '') + '>' + (r.working ? SPIN : '') +
        'Confirm as ' + esc(personName(p.ok ? p.person : signer() || '')) + '</span>' +
        '<span class="btn sm ghost' + (r.working ? ' off' : '') + '" data-dm="run-cancel" role="button" tabindex="0">Cancel</span></div>';
    } else {
      h += '<div class="acts">' + (r.error ? '' : '<span class="s12 t2">' + SPIN + ' Making the statement…</span>') + '</div>';
      if (r.error) h += '<div class="note dm-warn">' + esc(r.error) + '</div><div class="acts"><span class="btn sm ghost" data-dm="run-cancel" role="button" tabindex="0">Close</span></div>';
    }
    return h + '</div>';
  }

  // ---- the read view: the answer leads, each step is one line, the rest opens with a click ----
  function countOf(steps, state) { return steps.filter(function (st) { return st.state === state; }).length; }

  // The answer, worked out from the steps' states: "Not yet: 1 step broken by a cut, 1 to run again, 1 never run. 1 worked."
  function answerBits(steps) {   // "1 step broken by a cut", ...: each counts with its words
    var cut = countOf(steps, 'broken by a cut'), failed = countOf(steps, TEST_FAILED), again = countOf(steps, 'run it again'), never = countOf(steps, 'never run');
    var bits = [];
    if (cut) bits.push(cut + (cut === 1 ? ' step' : ' steps') + ' broken by a cut');
    if (failed) bits.push(failed + (failed === 1 ? ' step' : ' steps') + ' broken by a failed test');
    if (again) bits.push(again + ' to run again');
    if (never) bits.push(never + ' never run');
    return bits;
  }
  function answerLine(steps) {
    var bits = answerBits(steps), ok = countOf(steps, 'worked');
    if (!bits.length) return 'Yes: every step worked.';
    return 'Not yet: ' + bits.join(', ') + '.' + (ok ? ' ' + ok + ' worked.' : '');
  }
  function answerHtml(steps) {   // the same words; each count stays with its words on one line, the two lines are balanced
    var bits = answerBits(steps), ok = countOf(steps, 'worked');
    if (!bits.length) return esc(answerLine(steps));
    var last = bits.length - 1;
    var nb = function (t) { return '<span class="dm-nb">' + esc(t) + '</span>'; };   // the comma or full stop stays with its count
    return 'Not yet: ' + bits.map(function (b, i) { return nb(b + (i < last ? ',' : '.')); }).join(' ') + (ok ? ' ' + nb(ok + ' worked.') : '');
  }

  function clock(iso) { return iso ? clockTime(iso) : ''; }

  // A step's short reason, read from the app's own sentence about it.
  function whyOf(st) {
    var run = st.run || {};
    if (st.state === 'worked') return esc(personName(run.who) || 'Someone') + ' ran it' + (clock(run.at) ? ' at ' + clock(run.at) : '') + '.';
    if (st.state === 'run it again' && (st.changes || []).some(function (c) { return c.kind === 'no record'; })) {   // the run's record is not in the log: what changed cannot be told
      return 'Run' + (clock(run.at) ? ' at ' + clock(run.at) : '') + '; changes since are not known.';
    }
    if (st.state === 'run it again') return 'Changed since the run' + (clock(run.at) ? ' at ' + clock(run.at) : '') + '.';
    if (st.state === 'never run') return 'Nobody has run it yet.';
    if (st.state === TEST_FAILED) return st.test && st.test.result === 'timed out' ? 'Its test timed out.' : 'Its test failed.';
    var r = (st.reasons || [])[0];
    if (!r) return '';
    var gone = r.cut_part && r.nested ? r.cut_part : (r.culprit || r.needed || r.within || r.part);
    var title = esc(gone && gone.title != null ? gone.title : (gone && gone.id) || '');
    var more = st.reasons.length > 1 ? ' ' + (st.reasons.length - 1) + ' more.' : '';
    if (!r.cut_part) return title + ' is no longer in the product.' + more;
    return title + ' was cut' + (r.version && clock(r.version.at) ? ' at ' + clock(r.version.at) : '') + '.' + more;
  }

  // ---- pictures of the steps (docs/pins.md; the switch pins) ----
  var W = {   // stand-in words (picks page)
    pinNote: 'Pin a note', pinScreen: 'Pin this screen', addressLabel: 'Address of the page', addressHint: 'http://localhost:5173/paste',
    take: 'Take the picture', cancel: 'Cancel', taking: 'Taking the picture of the page…', failed: 'The picture was not taken: ',
    lost: 'The server could not be reached.', noAddress: 'Type the address of the page first.', pinCount: ' pins on this picture',
    onItsWay: 'On its way from another laptop', earlier: function (n) { return n + (n === 1 ? ' open pin' : ' open pins') + ' on an earlier picture'; }
  };
  var CAPTURE_EVERY_MS = 1000;
  function pinsOn() { return !!(window.App && App.switchOn && App.switchOn('pins')); }
  function pictureOf(stepId) {   // the newest picture of a step in the pins answer, or null
    var list = (S && S.pins && S.pins.pictures) || [], best = null;
    list.forEach(function (p) { if (p && p.step === stepId && (!best || String(p.at || '') >= String(best.at || ''))) best = p; });
    return best;
  }
  function pinsOf(picture) {
    return ((S && S.pins && S.pins.pins) || []).filter(function (p) { return p.picture === picture.id; })
      .map(function (p) { return { id: p.id, n: p.n, x: p.x, y: p.y, w: p.w, h: p.h, words: p.words, state: p.state }; });
  }
  function earlierOpen(stepId, newest) {   // the open pins on this step's older pictures: how many, and the newest of those pictures
    var pics = ((S && S.pins && S.pins.pictures) || []).filter(function (p) { return p && p.step === stepId && newest && p.id !== newest.id; });
    pics.sort(function (a, b) { return String(b.at || '').localeCompare(String(a.at || '')); });
    var n = 0, first = null;
    pics.forEach(function (p) {
      var open = pinsOf(p).filter(function (x) { return x.state !== 'done' && x.state !== 'wont'; }).length;
      if (open) { n += open; if (!first) first = p; }
    });
    return n ? { n: n, picture: first } : null;
  }
  function hostId(stepId) { return 'dm-pn-' + String(stepId).replace(/[^A-Za-z0-9_-]/g, '_'); }
  function pinsHtml(st) {
    var pic = pictureOf(st.id), cap = S.cap && S.cap.step === st.id ? S.cap : null;
    var h = '<div class="dm-pn">';
    if (pic && pic.here === false) h += '<div class="dm-pn-away s12 t3">' + esc(W.onItsWay) + '</div>';
    else if (pic) h += '<div class="dm-pn-pic" id="' + esc(hostId(st.id)) + '"></div>';
    var old = pic ? earlierOpen(st.id, pic) : null;
    if (old) h += '<div class="dm-pn-earlier s12"><span class="lk" role="link" tabindex="0" data-go="#/pins/' + esc(encodeURIComponent(old.picture.id)) + '">' + esc(W.earlier(old.n)) + '</span></div>';
    h += '<div class="acts dm-acts dm-pn-acts">';
    if (pic) h += '<span class="btn sm" data-go="#/pins/' + esc(pic.id) + '" role="button" tabindex="0">' + esc(W.pinNote) + '</span>';
    if (!cap) h += '<span class="btn sm" data-dm="pin-shot" data-id="' + esc(st.id) + '" role="button" tabindex="0">' + esc(W.pinScreen) + '</span>';
    h += '</div>';
    if (cap) {
      if (cap.state === 'ask' || cap.state === 'failed') {
        h += '<div class="dm-pn-ask"><label class="s12 t2" for="dm-pa-' + esc(hostId(st.id)) + '">' + esc(W.addressLabel) + '</label>' +
          '<input class="dm-in dm-pn-in" id="dm-pa-' + esc(hostId(st.id)) + '" data-f="pinaddr" type="text" value="' + esc(cap.address) + '" placeholder="' + esc(W.addressHint) + '">' +
          '<div class="acts dm-acts"><span class="btn sm pri" data-dm="pin-go" role="button" tabindex="0">' + esc(W.take) + '</span>' +
          '<span class="btn sm ghost" data-dm="pin-cancel" role="button" tabindex="0">' + esc(W.cancel) + '</span></div>';
        if (cap.why) h += '<div class="note dm-warn dm-pn-why">' + esc(cap.why) + '</div>';
        h += '</div>';
      } else h += '<div class="s12 t2 dm-pn-run">' + SPIN + ' ' + esc(W.taking) + '</div>';
    }
    return h + '</div>';
  }
  function takePins(j) { if (S) S.pins = j && typeof j === 'object' ? j : null; }
  function dropLayers() {
    Object.keys(S.layers).forEach(function (k) { var l = S.layers[k]; if (l.handle && l.handle.destroy) { try { l.handle.destroy(); } catch (e) { /* gone with its element */ } } });
    S.layers = {};
  }
  function syncLayers(el, fresh) {   // each open step's picture is drawn by App.pins.layer into its own host; a redraw of the html makes new hosts
    if (!pinsOn() || !window.App || !App.pins || !App.pins.layer) return;
    var d = demo(), want = {};
    if (fresh) dropLayers();
    (d ? d.steps : []).forEach(function (st) {
      var pic = (S.open[st.id] || (S.run && S.run.step === st.id)) ? pictureOf(st.id) : null;
      if (pic && pic.here !== false) want[st.id] = pic;
    });
    Object.keys(S.layers).forEach(function (k) { if (!want[k]) { var l = S.layers[k]; if (l.handle && l.handle.destroy) l.handle.destroy(); delete S.layers[k]; } });
    Object.keys(want).forEach(function (k) {
      var pic = want[k], opts = { picture: pic, pins: pinsOf(pic), mode: 'view', selected: null }, have = S.layers[k];
      if (have && have.picture === pic.id) { if (have.handle && have.handle.update) have.handle.update(opts); return; }
      var host = el.querySelector ? el.querySelector('#' + hostId(k)) : null;
      if (host) S.layers[k] = { picture: pic.id, handle: App.pins.layer(host, opts) };
    });
  }
  function startCapture(stepId) { S.cap = { step: stepId, state: 'ask', address: '', why: '' }; render(); }
  function takeShot() {
    var c = S && S.cap;
    if (!c || c.state === 'running') return;
    var address = (c.address || '').trim();
    if (!address) { c.why = W.noAddress; render(); return; }
    c.state = 'running'; c.why = ''; render();
    var fail = function (why) { if (S && S.cap === c) { c.state = 'failed'; c.why = why; render(); } };
    App.post('/api/pins/capture', { address: address, step: c.step }).then(function (res) {
      if (!S || S.cap !== c) return;
      if (!(res.status === 202 && res.body && res.body.id)) { fail(refusal(res)); return; }
      var w = App.watch('/api/pins/capture/' + encodeURIComponent(res.body.id), CAPTURE_EVERY_MS, function (j) {
        if (!j || j.state === 'running') return;
        w.stop();
        if (!S || S.cap !== c) return;
        if (j.state === 'done') { S.cap = null; App.get('/api/pins').then(function (a) { takePins(a); if (S) render(); }, function () { /* the watch asks again */ }); }
        else fail(W.failed + String(j.why || ''));
      });
    }).then(null, function () { fail(W.lost); });
  }

  function stepHtml(st) {
    var broken = isBroken(st);
    var running = !!(S.run && S.run.step === st.id);
    var open = running || !!S.open[st.id];
    var h = '<div class="dm-step dm-rs' + (open ? ' dm-on' : '') + '" data-step="' + esc(st.id) + '">' +
      '<div class="dm-row" data-dm="step-toggle" data-id="' + esc(st.id) + '" role="button" tabindex="0" aria-expanded="' + (open ? 'true' : 'false') + '">' +
      (PILLS[st.state] || '<span class="pill dm-st">' + esc(st.state) + '</span>') +
      '<span class="dm-text">' + esc(st.text) + '</span><span class="dm-why">' + whyOf(st) + '</span><span class="dm-chev"></span></div>';
    if (open) {
      h += '<div class="dm-more">';
      if (st.parts && st.parts.length) h += '<div class="dm-pl"><span class="dm-lab">Parts</span>' + partsHtml(st.parts) + '</div>';
      h += stepDetail(st);
      if (testsOn()) h += testHtml(st);
      if (pinsOn()) h += pinsHtml(st);
      if (!broken && !running) h += '<div class="acts dm-acts"><span class="btn sm" data-dm="ran" data-id="' + esc(st.id) + '" role="button" tabindex="0">I ran it and it worked</span></div>';
      h += runPanel(st) + '</div>';
    }
    return h + '</div>';
  }

  function foldHtml(key, label, open, body) {
    return '<div class="dm-fold' + (open ? ' dm-on' : '') + '"><div class="dm-fh" data-dm="' + key + '" role="button" tabindex="0" aria-expanded="' + (open ? 'true' : 'false') + '">' +
      '<span class="dm-chev"></span>' + esc(label) + '</div>' + (open ? '<div class="dm-fb">' + body + '</div>' : '') + '</div>';
  }

  function videoRow() { return App.videoRow ? App.videoRow(function () { if (S) render(); }) : ''; }   // the "Demo video" row (screen-video.js): nothing while its switch is off

  function readHtml() {
    var d = demo(), a = S.ans;
    var steps = d.steps.slice().sort(function (x, y) { return (x.rank - y.rank) || (x.number - y.number); });
    var dl = deadline() ? deadlineLine(deadline()).replace(/ \(\d{4}-\d\d-\d\dT[^)]*\)/, '') : '';
    var h = '<div class="dm-grid"><div class="dm-wrap"><div class="dm-col" id="dm-col"><div class="dm-name">Can we demo right now?</div>';
    h += '<div class="dm-answer">' + answerHtml(steps) + '</div>';
    if (dl) h += '<div class="dm-dl">' + dl + '</div>';
    if (S.section) h += '<div class="acts dm-acts dm-secbar"><span class="btn sm" data-dm="edit" role="button" tabindex="0">' + ico(ICON.pencil) + 'Edit the steps</span></div>';   // on Event the top bar is Event's own
    if (!signer() && !(S.section && S.hostNote)) h += '<div class="note dm-warn dm-nosigner">No one is set to confirm changes on this laptop, so nothing here can be confirmed. <span class="lk dm-link" data-go="' + App.changeHref('') + '">Open ' + App.changeIn() + '</span></div>';   // stand-in words (picks page)
    h += '<div class="dm-list' + (testsOn() ? ' dm-tx' : '') + '">' + steps.map(stepHtml).join('') + '</div>' + videoRow() + '</div></div>';
    // the check's own small print, in the right column
    h += '<aside class="dm-side"><div class="dm-sh">About this check</div>';
    if (d.demo && d.demo.signer) {
      h += '<div class="s12 t2 dm-by">Steps confirmed by ' + esc(personName(d.demo.signer)) + (d.demo.at ? ' at ' + esc(when(d.demo.at)) : '') + '.</div>';
    }
    if (d.files && d.files.line) h += '<div class="s12 t2 dm-files">' + esc(d.files.line) + '</div>';
    var means = ''; steps.forEach(function (st) { if (!means && st.worked_means) means = st.worked_means; });
    if (means) h += foldHtml('worked-toggle', 'What “worked” means', S.workedOpen, '<div class="dm-det">' + esc(means) + '.</div>');
    var see = '';
    (d.cannot_see || []).forEach(function (t) { see += '<div class="dm-li"><span class="tk"><i></i></span><span class="dm-lt">' + esc(t) + '</span></div>'; });
    if (testsOn()) {   // the tests part's own summary and cannot-see lines come after the answer's
      [d.tests.line].concat(d.tests.cannot_see || []).forEach(function (t) {
        if (t) see += '<div class="dm-li"><span class="tk"><i></i></span><span class="dm-lt">' + esc(t) + '</span></div>';
      });
    }
    h += foldHtml('see-toggle', 'What this cannot see', S.seeOpen, see);
    return h + '</aside></div>';
  }

  function emptyHtml() {
    return '<div class="dm-wrap"><div class="dm-col">' + (deadline() ? '<div class="dm-dl">' + deadlineLine(deadline()) + '</div>' : '') + '<div class="dm-empty"><div class="emptyst"><span class="ic">' + ico(ICON.demo) + '</span>' +
      '<b style="color:var(--text)">No demo steps yet</b>' +
      '<span class="s12">Demo steps are the few things a person does, in order, to show the product, each tied to the parts it shows. ' +
      'Once they are confirmed, this page says for each step whether it worked, needs running again or is broken by a cut.</span>' +
      '<div class="acts" style="gap:8px"><span class="btn pri" data-dm="start-write">Write the demo steps</span></div></div></div></div></div>';
  }

  // ---- the run: draft, show, sign ----
  function parseRun(text, st) {   // what the page shows is read back from the statement, never from the click
    var o = null;
    try { o = JSON.parse(text); } catch (e) { /* not JSON */ }
    if (!o || o.what !== 'demo run') return { ok: false, why: 'Cannot confirm: this page could not read the statement as a demo run.' };
    if (o.step !== st.id) return { ok: false, why: 'Cannot confirm: the statement is for another step than the one pressed.' };
    return { ok: true, person: o.person, run: o.run };
  }

  function passkeyReady() {   // true when this person has an admitted passkey here (or the page cannot tell)
    if (!signer()) return Promise.resolve(false);
    return App.get('/api/passkey').then(function (a) { return !a || a.state === 'admitted' || a.state === 'github'; }, function () { return true; });
  }

  function startRun(id) {
    if (!S || (S.run && S.run.working)) return;
    var r = S.run = { step: id, working: true, draft: null, error: null, passkey: false, done: false };
    render();
    passkeyReady().then(function (ok) {
      if (!ok) { r.passkey = true; r.working = false; return null; }
      return App.post('/api/demo/runs', { step: id }).then(function (res) {
        if (res.status === 201 && res.body && res.body.id && typeof res.body.statement === 'string') r.draft = { id: res.body.id, statement: res.body.statement };
        else r.error = refusal(res);
        r.working = false;
      });
    }).then(null, function () { r.error = 'The server could not be reached.'; r.working = false; })
      .then(function () { if (S && S.run === r) render(); });
  }

  function signRun() {
    var r = S && S.run;
    if (!r || !r.draft || r.working) return;
    var d = demo(), st = d && d.steps.filter(function (x) { return x.id === r.step; })[0];
    if (!st || !parseRun(r.draft.statement, st).ok) return;
    r.working = true; r.error = null;
    render();
    App.signDraft(r.draft.id, r.draft.statement).then(function (res) {
      r.working = false;
      if (res.ok) { r.done = true; r.signed = parseRun(r.draft.statement, st).run; r.before = st.state; r.draft = null; refresh(); }
      else if (res.passkey) { r.passkey = true; r.draft = null; }
      else r.error = res.reason;
      if (S && S.run === r) render();
    });
  }

  function refresh() {
    var path = answerPath();
    App.get(path).then(function (j) { takeAnswer(j); if (S) render(); }, function () { /* the watch asks again */ });
  }

  // ---- writing the steps ----
  function blankStep() { return { key: S.nextKey++, id: null, text: '', parts: [], origText: null, origParts: [] }; }

  function localOf(utc) {   // "2026-12-05T17:00:00Z" as the value of a datetime-local field, in the browser's time zone
    var t = Date.parse(utc);
    if (isNaN(t)) return '';
    var d = new Date(t);
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + 'T' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function utcOf(local) {   // a datetime-local value, in the browser's time zone, as UTC text; null when it cannot be read
    if (local === '') return '';
    var t = Date.parse(local);
    return isNaN(t) ? null : new Date(t).toISOString().replace(/\.\d{3}Z$/, 'Z');
  }

  function openEditor(blank) {
    var d = blank ? null : demo();
    var steps = d ? d.steps.slice().sort(function (a, b) { return a.number - b.number; }).map(function (st) {
      var ids = (st.parts || []).map(function (p) { return p.id; });
      return { key: S.nextKey++, id: st.id, text: st.text, parts: ids.slice(), origText: st.text, origParts: ids.slice() };
    }) : [blankStep()];
    var dl = deadline(), at = dl && dl.at ? dl.at : '';
    S.ed = { steps: steps, deadline: localOf(at), deadlineText: at, fromEvent: eventDeadline(), deadlineEdited: false, draft: null, busy: false, foot: null, mode: 'edit' };
    S.run = null;
    S.mode = 'edit';
    render();
  }

  function sameSet(a, b) {
    if (a.length !== b.length) return false;
    return a.every(function (x) { return b.indexOf(x) >= 0; });
  }
  function changedStep(st) { return !!st.id && (st.text !== st.origText || !sameSet(st.parts, st.origParts)); }
  function stepByKey(key) { var f = null; S.ed.steps.forEach(function (st) { if (String(st.key) === String(key)) f = st; }); return f; }

  function payload() {   // the steps as POST /api/demo/drafts takes them; a changed step has no id
    var steps = S.ed.steps.map(function (st) {
      var o = { text: st.id && !changedStep(st) ? st.origText : st.text.trim(), parts: st.id && !changedStep(st) ? st.origParts.slice() : st.parts.slice() };
      if (st.id && !changedStep(st)) o.id = st.id;
      return o;
    });
    if (S.ed.fromEvent) return { steps: steps, deadline: '' };   // the event's deadline is the deadline
    return { steps: steps, deadline: S.ed.deadlineEdited ? utcOf(S.ed.deadline) : S.ed.deadlineText };
  }

  function problem() {   // the first thing in the way of reviewing, as one plain line, or null
    var steps = S.ed.steps;
    if (!steps.length) return 'Add at least one step.';
    if (steps.length > MAX_STEPS) return 'A demo has at most ' + MAX_STEPS + ' steps.';
    for (var i = 0; i < steps.length; i++) {
      var st = steps[i], n = i + 1;
      if (!st.text.trim()) return 'Step ' + n + ' has no words yet.';
      if (st.text.length > MAX_TEXT) return 'Step ' + n + ' is longer than ' + MAX_TEXT + ' characters.';
      if (!st.parts.length) return 'Step ' + n + ' shows no part yet. Pick at least one.';
      if (st.parts.length > MAX_PARTS) return 'Step ' + n + ' shows more than ' + MAX_PARTS + ' parts.';
    }
    if (!S.ed.fromEvent && S.ed.deadlineEdited && utcOf(S.ed.deadline) === null) return 'The deadline is not a time this page can read.';
    return null;
  }

  function review() {
    var ed = S && S.ed;
    if (!ed || ed.busy) return;
    var why = problem();
    if (why) { ed.foot = why; render(); return; }
    ed.busy = true; ed.foot = null;
    render();
    App.post('/api/demo/drafts', payload()).then(function (r) {
      if (r.status === 201 && r.body && r.body.id && typeof r.body.statement === 'string') {
        ed.draft = { id: r.body.id, statement: r.body.statement }; ed.mode = 'review'; S.mode = 'review';
      } else ed.foot = refusal(r);
    }, function () { ed.foot = 'The server could not be reached.'; })
      .then(function () { ed.busy = false; if (S && S.ed === ed) render(); });
  }

  function parseSteps(text) {   // the statement read back: { person, deadline, steps: [{id, parts, text}] } or null
    var o = null;
    try { o = JSON.parse(text); } catch (e) { return null; }
    if (!o || o.what !== 'demo steps' || !Array.isArray(o.steps) || typeof o.deadline !== 'string') return null;
    var steps = [];
    for (var i = 0; i < o.steps.length; i++) {
      var s = String(o.steps[i]), a = s.indexOf('|'), b = a < 0 ? -1 : s.indexOf('|', a + 1);
      if (b < 0) return null;
      steps.push({ id: s.slice(0, a), parts: s.slice(a + 1, b).split(',').filter(Boolean), text: s.slice(b + 1) });
    }
    return { person: o.person, deadline: o.deadline, steps: steps };
  }

  function signSteps() {
    var ed = S && S.ed;
    if (!ed || !ed.draft || ed.busy || !parseSteps(ed.draft.statement)) return;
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

  function editHtml() {
    var ed = S.ed, h = '<div class="dm-wrap"><div class="dm-col" id="dm-col"><div class="dm-name">Edit the demo steps <span class="tag">Draft</span></div>';
    h += '<div class="s12 t2 dm-sum">Write what a person does, in order, and pick the parts each step shows. ' +
      'A step you leave as it is keeps its runs. Change its words or its parts and it becomes a new step, which starts as “Never run”.</div>';
    h += '<div class="dm-list">';
    ed.steps.forEach(function (st, i) {
      var changed = changedStep(st);
      h += '<div class="dm-step dm-ed"><span class="dm-n">' + (i + 1) + '</span><div class="dm-b">' +
        '<textarea class="dm-in" rows="1" data-f="text:' + st.key + '" placeholder="What a person does, for example: Open the calendar and book a shift" maxlength="' + MAX_TEXT + '">' + esc(st.text) + '</textarea>';
      h += '<div class="dm-parts">';
      st.parts.forEach(function (id) {
        var t = titleOf(id), live = isLive(id);
        h += '<span class="tag dm-part" title="' + esc(t) + '"><span class="trunc">' + esc(t) + (live ? '' : ' (cut)') + '</span>' +
          '<span class="dm-x" data-dm="ed-part-rm" data-key="' + st.key + '" data-part="' + esc(id) + '" title="Remove this part">×</span></span>';
      });
      var free = liveParts().filter(function (p) { return st.parts.indexOf(p.id) < 0; });
      if (free.length && st.parts.length < MAX_PARTS) {
        h += '<select class="dm-sel" data-f="addpart:' + st.key + '"><option value="">Add a part…</option>' +
          free.map(function (p) { return '<option value="' + esc(p.id) + '">' + esc(p.title) + '</option>'; }).join('') + '</select>';
      }
      h += '</div>';
      if (st.id) {
        h += '<div class="s12 dm-note' + (changed ? ' dm-warn' : ' t3') + '">' + (changed ?
          'Changed: this becomes a new step and starts as “Never run”. The old step and its runs stay with the old demo. ' +
          '<span class="lk dm-link" data-dm="ed-undo" data-key="' + st.key + '">Put the old words and parts back</span>' :
          'Unchanged: this step keeps its runs.') + '</div>';
      } else {
        h += '<div class="s12 t3 dm-note">New step: it starts as “Never run”.</div>';
      }
      h += '<div class="acts dm-acts">' +
        '<span class="btn sm ghost' + (i === 0 ? ' off' : '') + '" data-dm="ed-up" data-key="' + st.key + '">Move up</span>' +
        '<span class="btn sm ghost' + (i === ed.steps.length - 1 ? ' off' : '') + '" data-dm="ed-down" data-key="' + st.key + '">Move down</span>' +
        '<span class="btn sm ghost" data-dm="ed-rm" data-key="' + st.key + '">Remove step</span></div>';
      h += '</div></div>';
    });
    h += '</div><div class="acts dm-acts"><span class="btn' + (ed.steps.length >= MAX_STEPS ? ' off' : '') + '" data-dm="ed-add">' + ico(ICON.plus) + 'Add a step</span></div>';
    if (ed.fromEvent) {
      h += '<div class="dm-dlrow"><span class="s12 t2 dm-evdl">The deadline is the event\'s, so it is not asked here. ' +
        '<span class="lk dm-link" data-go="#/event">See the event</span></span></div>';
    } else {
      h += '<div class="dm-dlrow"><label class="s12 t2" for="dm-deadline">Deadline (your time)</label>' +
        '<input class="dm-in dm-date" id="dm-deadline" type="datetime-local" data-f="deadline" value="' + esc(ed.deadline) + '">' +
        '<span class="btn sm ghost' + (ed.deadline === '' ? ' off' : '') + '" data-dm="ed-deadline-clear">No deadline</span></div>';
    }
    if (ed.foot) h += '<div class="note dm-warn dm-foot">' + esc(ed.foot) + '</div>';
    h += '<div class="acts dm-bar"><span class="btn pri' + (ed.busy ? ' off' : '') + '" data-dm="ed-review">' + (ed.busy ? SPIN : '') + 'Review and confirm</span>' +
      '<span class="btn ghost" data-dm="ed-cancel">Cancel<kbd>Esc</kbd></span></div>';
    return h + '</div></div>';
  }

  function reviewHtml() {
    var ed = S.ed, st = ed.draft.statement, p = parseSteps(st);
    var h = '<div class="dm-wrap"><div class="dm-col" id="dm-col"><div class="dm-name">You are about to confirm <span class="tag">Draft</span></div>';
    var known = {};
    (demo() ? demo().steps : []).forEach(function (s) { known[s.id] = true; });
    if (p) {
      h += '<div class="s12 t2 dm-sum"><b>' + esc(personName(p.person)) + '</b> confirms these demo steps, in this order:</div><div class="dm-list">';
      p.steps.forEach(function (s, i) {
        h += '<div class="dm-step"><span class="dm-n">' + (i + 1) + '</span><div class="dm-b"><div class="dm-top"><span class="dm-text">' + esc(s.text) + '</span>' +
          (known[s.id] ? '<span class="tag">Same step, keeps its runs</span>' : '<span class="tag">New step, starts as Never run</span>') + '</div>' +
          partsHtml(s.parts.map(function (id) { return { id: id, title: titleOf(id) }; })) + '</div></div>';
      });
      h += '</div><div class="dm-dl">' + (p.deadline === '' ? (eventDeadline() ? 'The deadline is the event\'s.' : 'No deadline is set.') : 'Deadline: ' + esc(when(p.deadline)) + ' (' + esc(p.deadline) + ').') + '</div>';
    } else {
      h += '<div class="note dm-warn">This page could not read the statement, so nothing can be confirmed. The exact text is below.</div>';
    }
    var w = App.signWords();
    h += '<div class="s12 t2 dm-sum">' + esc(w.will) + ':</div><div class="dm-code">' + esc(st) + '</div>';
    if (ed.passkey) {
      h += '<div class="note dm-warn">' + esc(w.none) + (w.desktop || w.github ? '' : ' Make one in ' + App.changeIn() + '. ' +
        '<span class="lk dm-link" data-go="' + App.changeHref('') + '">Open ' + App.changeIn() + '</span>') + '</div>';   // stand-in words (picks page)
    }
    if (ed.foot) h += '<div class="note dm-warn dm-foot">' + esc(ed.foot) + '</div>';
    h += '<div class="acts dm-bar"><span class="btn pri' + (ed.busy || !p ? ' off' : '') + '" data-dm="ed-sign">' + (ed.busy ? SPIN : '') +
      'Confirm as ' + esc(personName(p ? p.person : signer() || '')) + '</span><span class="btn ghost' + (ed.busy ? ' off' : '') + '" data-dm="ed-back">Back<kbd>Esc</kbd></span></div>';
    return h + '</div></div>';
  }

  // ---- drawing ----
  function answerPath() {
    return '/api/demo' + (S && S.idea ? '?idea=' + encodeURIComponent(S.idea) : '');
  }
  function takeAnswer(j) {
    if (!S) return;
    S.ans = j; S.loaded = true;
    var r = S.run, d = j && j.demo;   // the read that shows the run ends the "Confirmed" line: this step's run, or a step that now says Worked
    if (r && r.done && d) d.steps.forEach(function (st) {
      if (st.id === r.step && ((st.run && st.run.id === r.signed) || (st.state === 'worked' && r.before !== 'worked'))) S.run = null;
    });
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
    if (!S.ans || !S.ans.demo) return S.mode === 'read' ? emptyHtml() : (S.mode === 'review' ? reviewHtml() : editHtml());
    return S.mode === 'review' ? reviewHtml() : S.mode === 'edit' ? editHtml() : readHtml();
  }

  var CRUMB = '<div class="crumb"><span>Demo</span></div><span class="grow"></span>';

  // ---- events (on the document, so the top bar is covered too) ----
  function closestOf(t, sel) { return t && t.closest ? t.closest(sel) : null; }
  function attr(n, name) { return n.getAttribute(name); }

  function onClick(e) {
    if (!S) return;
    var n = closestOf(e.target, '[data-dm]');
    if (!n) return;
    var a = attr(n, 'data-dm'), key = attr(n, 'data-key'), ed = S.ed;
    if (a === 'ran') { S.focusRun = true; startRun(attr(n, 'data-id')); }   // focus moves into the panel once it is drawn
    else if (a === 'pin-shot') startCapture(attr(n, 'data-id'));
    else if (a === 'pin-go') takeShot();
    else if (a === 'pin-cancel') { if (S.cap && S.cap.state !== 'running') { S.cap = null; render(); } }
    else if (a === 'run-sign') signRun();
    else if (a === 'run-cancel') { if (!S.run || !S.run.working) { S.run = null; render(); } }
    else if (a === 'edit') openEditor(false);
    else if (a === 'start-write') openEditor(true);
    else if (a === 'see-toggle') { S.seeOpen = !S.seeOpen; render(); }
    else if (a === 'worked-toggle') { S.workedOpen = !S.workedOpen; render(); }
    else if (a === 'out-toggle') { var oid = attr(n, 'data-id'); S.outOpen[oid] = !S.outOpen[oid]; render(); }
    else if (a === 'step-toggle') { var sid = attr(n, 'data-id'); S.open[sid] = !S.open[sid]; render(); }
    else if (a === 'ed-cancel') cancelEdit();
    else if (a === 'ed-review') review();
    else if (a === 'ed-back') { if (ed && !ed.busy) { ed.mode = 'edit'; S.mode = 'edit'; ed.draft = null; ed.foot = null; ed.passkey = false; render(); } }
    else if (a === 'ed-sign') signSteps();
    else if (ed && S.mode === 'edit') {
      var st = key != null ? stepByKey(key) : null, i = st ? ed.steps.indexOf(st) : -1;
      if (a === 'ed-add') { if (ed.steps.length < MAX_STEPS) { ed.steps.push(blankStep()); ed.foot = null; render(); } }
      else if (a === 'ed-rm' && st) { ed.steps.splice(i, 1); ed.foot = null; render(); }
      else if (a === 'ed-up' && st && i > 0) { ed.steps.splice(i - 1, 0, ed.steps.splice(i, 1)[0]); render(); }
      else if (a === 'ed-down' && st && i < ed.steps.length - 1) { ed.steps.splice(i + 1, 0, ed.steps.splice(i, 1)[0]); render(); }
      else if (a === 'ed-undo' && st) { st.text = st.origText; st.parts = st.origParts.slice(); render(); }
      else if (a === 'ed-part-rm' && st) { var id = attr(n, 'data-part'); st.parts = st.parts.filter(function (p) { return p !== id; }); render(); }
      else if (a === 'ed-deadline-clear') { ed.deadline = ''; ed.deadlineEdited = true; render(); }
    }
  }

  function cancelEdit() {
    if (!S || !S.ed || S.ed.busy) return;
    S.ed = null; S.mode = 'read'; render();
  }

  function mine(t) { return !S.section || !!(t && t.closest && t.closest('.dm-sec')); }   // as a section on Event, only what is inside it is Demo's

  function onInput(e) {
    if (S && !mine(e.target)) return;
    if (S && S.cap && e.target && e.target.getAttribute && e.target.getAttribute('data-f') === 'pinaddr') { S.cap.address = oneLine(e.target.value); return; }
    if (!S || !S.ed || S.mode !== 'edit') return;
    var t = e.target, f = t && t.getAttribute ? t.getAttribute('data-f') : null;
    if (f == null) return;
    var ed = S.ed, i = f.indexOf(':'), name = i < 0 ? f : f.slice(0, i), key = i < 0 ? null : f.slice(i + 1);
    if (name === 'text') { var st = stepByKey(key); if (st) st.text = oneLine(t.value); }
    else if (name === 'addpart') {
      var s2 = stepByKey(key);
      if (s2 && t.value && s2.parts.indexOf(t.value) < 0 && s2.parts.length < MAX_PARTS) s2.parts.push(t.value);
    } else if (name === 'deadline') { ed.deadline = t.value || ''; ed.deadlineEdited = true; }
    ed.foot = null;
    render();
  }

  function onKey(e) {
    if (!S) return;
    if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.getAttribute && /^((step|worked|see|out)-toggle|ran|run-sign|run-cancel|pin-shot|pin-go|pin-cancel)$/.test(e.target.getAttribute('data-dm') || '')) {
      if (e.preventDefault) e.preventDefault();
      onClick({ target: e.target });
      return;
    }
    if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.getAttribute && e.target.getAttribute('role') === 'button' &&
        e.target.getAttribute('data-go') && e.target.click && mine(e.target)) {   // a link drawn as a button (a button that goes to an address): the frame follows a click
      if (e.preventDefault) e.preventDefault();
      e.target.click();
      return;
    }
    if (e.key !== 'Escape' || !mine(e.target)) return;   // on Event, Escape in Event's own editor is Event's
    if (S.mode === 'edit') cancelEdit();
    else if (S.mode === 'review' && S.ed && !S.ed.busy) { S.ed.mode = 'edit'; S.mode = 'edit'; S.ed.draft = null; S.ed.foot = null; S.ed.passkey = false; render(); }
  }

  // ---- the section: this screen's content on the Event screen (the switch tabs_seven) ----
  // Event gives a slot in its page; the section draws into an element of its own, kept between Event's redraws and set
  // into the new slot each time Event replaces its html, so what is open, typed or drawn here is not torn down by Event's draw.
  var rootEl = null;
  function rootFor(host) {   // a kept element when the page can make one, else the host itself
    if (!rootEl && typeof document !== 'undefined' && document.createElement) { rootEl = document.createElement('div'); rootEl.className = 'dm-sec-root'; }
    return rootEl || host;
  }
  function keepFocus() {   // before Event replaces its html: what is focused in the section, put back by the returned function
    var a = typeof document !== 'undefined' ? document.activeElement : null, root = rootEl;
    if (!S || !root || !a || !a.getAttribute || !root.contains || !root.contains(a)) return null;
    var key = a.getAttribute('data-f'), dm = a.getAttribute('data-dm'), id = a.getAttribute('data-id'), s0 = a.selectionStart, s1 = a.selectionEnd;
    return function () {
      var n = null;
      if (key != null) n = root.querySelector('[data-f="' + key + '"]');
      else if (dm && root.querySelectorAll) {
        var all = root.querySelectorAll('[data-dm="' + dm + '"]');
        for (var i = 0; i < all.length; i++) if (all[i].getAttribute('data-id') === id) { n = all[i]; break; }
      }
      if (!n || !n.focus || n === document.activeElement) return;
      n.focus();
      if (key != null) { try { n.setSelectionRange(s0, s1); } catch (e) { /* not a text field */ } }
    };
  }
  App.demoSection = {
    mount: function (host, ctx) { if (!S) start(ctx, true); },
    draw: function (host, ctx, opts) {   // `host` is the slot on Event's page; none while Event shows an editor (the state stays); opts.noSignerShown: Event already shows the no-signer note
      if (!S || !S.section) return;
      S.ctx = ctx;
      S.hostNote = !!(opts && opts.noSignerShown);
      if (!host) return;
      var el = rootFor(host);
      if (el !== host && el.parentNode !== host) host.appendChild(el);
      paint(el, ctx);
    },
    unmount: function () { if (S && S.section) { stop(); rootEl = null; } },
    keep: keepFocus,
    ready: function () { return !!(S && S.section && S.loaded); },
    state: function () { return S; }
  };

  function start(ctx, section) {
    S = fresh();
    S.ctx = ctx;
    S.section = !!section;
    startWatch(ctx.ver && ctx.ver.idea_id ? ctx.ver.idea_id : null);
    listeners = [['click', onClick], ['input', onInput], ['keydown', onKey]];
    listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
  }
  function stop() {
    (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
    listeners = null;
    if (S && S.watch) S.watch.stop();
    if (S && S.pinsWatch) S.pinsWatch.stop();
    if (S) dropLayers();
    S = null;
  }

  function paint(el, ctx) {   // draws the answer into `el` and keeps focus, selection, scroll and the pictures' layers across it
    if (!S) return;
    S.ctx = ctx;
    var idea = ctx.ver && ctx.ver.idea_id ? ctx.ver.idea_id : null;
    if (idea && idea !== S.idea) startWatch(idea);   // the drawn idea is known: ask for its demo
    if (pinsOn() && !S.pinsWatch) S.pinsWatch = App.watch('/api/pins', EVERY_MS, takePins);   // the pictures and pins, read only with the switch on
    var out = html();
    if (S.section && out) out = '<div class="dm-sec">' + out + '</div>';   // the section's own box: its events are told by it
    if (el._html === out) { syncLayers(el, false); return; }
    var box = el.querySelector ? el.querySelector('.dm-wrap') : null, scroll = box ? box.scrollTop : 0;
    var a = typeof document !== 'undefined' ? document.activeElement : null;
    var key = a && a.getAttribute ? a.getAttribute('data-f') : null, s0, s1;
    var runStep = S.run ? S.run.step : S.lastRunStep;
    if (S.run) S.lastRunStep = S.run.step;
    var fold = a && a.getAttribute && key == null ? a.getAttribute('data-dm') : null;   // a row or fold that opens: focus stays on it
    var foldId = fold ? a.getAttribute('data-id') : null;
    if (key != null) { s0 = a.selectionStart; s1 = a.selectionEnd; }
    U.setHtml(el, out);
    var again = el.querySelector ? el.querySelector('.dm-wrap') : null;
    if (again && scroll) again.scrollTop = scroll;   // a redraw keeps the scroll position
    if (key != null && el.querySelector) {
      var n = el.querySelector('[data-f="' + key + '"]');
      if (n) { n.focus(); try { n.setSelectionRange(s0, s1); } catch (e2) { /* not a text field */ } }
    } else if (fold && /^((step|worked|see|out)-toggle|ran|run-sign|run-cancel)$/.test(fold) && el.querySelectorAll) {
      var found = null, opens = el.querySelectorAll('[data-dm="' + fold + '"]');
      for (var i = 0; i < opens.length; i++) if (opens[i].getAttribute('data-id') === foldId) { found = opens[i]; break; }
      if (!found && /^(ran|run-)/.test(fold)) {   // the run panel opened, changed or closed: focus goes to its first button, or back to the step's row
        var btns = el.querySelectorAll('.dm-run [role="button"]');
        if (btns.length) found = btns[0];
        else {
          var rows = el.querySelectorAll('[data-dm="step-toggle"]');
          for (var j = 0; j < rows.length; j++) if (rows[j].getAttribute('data-id') === runStep) { found = rows[j]; break; }
        }
      } else if (fold === 'ran' && found) {   // pressed: the panel is drawn under the step, move into it
        var inside = el.querySelectorAll('.dm-run [role="button"]');
        if (inside.length) found = inside[0];
      }
      if (found && found.focus) found.focus();
    }
    syncLayers(el, true);
    if (S.focusRun && el.querySelectorAll) {   // "I ran it" was pressed: the panel's first button takes focus when it is there
      var first = el.querySelectorAll('.dm-run [role="button"]');
      if (first.length && first[0].focus) { first[0].focus(); S.focusRun = false; }
    }
  }

  var def = {
    built: true, nav: 'demo',
    topbar: function () {
      var edit = S && S.mode === 'read' && demo() ? '<span class="btn" data-dm="edit">' + ico(ICON.pencil) + 'Edit the steps</span>' : '';
      return CRUMB + edit + U.topRight('Search');
    },
    mount: function (el, ctx) { start(ctx, false); },
    draw: function (el, ctx) { if (S && !S.section) paint(el, ctx); },
    unmount: stop,
    // the plain functions, so tests can call them
    state: function () { return S; },
    payload: function () { return S && S.ed ? payload() : null; },
    reasonLine: reasonLine, changeLine: changeLine, deadlineLine: deadlineLine
  };
  App.screen('demo', def);
})();
