// The review of a part (docs/review-screen.md): what one All-Nighter agent promised for its part of the plan, whether
// each promise is checked and passing, what it changed, and the code itself. #/review/<run>/<n> is the closed view
// (a summary for anyone), #/review/<run>/<n>/code the opened one (the promises with their tests beside the files and
// their lines). It reads GET /api/agents every 2 seconds (its own loop, so a refusal's reason can be shown) and
// GET /api/agents/<run>/<n>/diff once on entering and again when the agent's state or its merge changes; the diff answer's
// `review` carries the promises and the plain sentences. It writes through POST /api/agents/<run>/<n>/merge only.
// Every text from the server is set as text, never as markup. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico;

  var EVERY_MS = 2000;           // the agents answer is read again this often while the screen is shown
  var NUMBERS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'];
  var ORDER = ['passing', 'reported', 'tests-failed', 'not-done', 'not-reported', 'not-checked'];
  var STATE_WORDS = {   // the pill's words and the sentence's words, by state
    'passing': { pill: 'Checked and passing', said: 'checked and passing', dot: 'go' },   // stand-in words (review of a part)
    'reported': { pill: 'Reported done, not tested yet', said: 'reported done but not tested yet', dot: 'attn' },   // stand-in words (review of a part)
    'tests-failed': { pill: 'Failing the tests', said: 'failing the tests', dot: 'stop' },   // stand-in words (review of a part)
    'not-done': { pill: 'Not done', said: 'not done', dot: 'stop' },   // stand-in words (review of a part)
    'not-reported': { pill: 'Not reported', said: 'not reported', dot: 'attn' },   // stand-in words (review of a part)
    'not-checked': { pill: 'Not checked yet', said: 'not checked yet', dot: 'hollow' }   // stand-in words (review of a part)
  };
  var CUT_NOTE = 'The diff is cut here.';   // stand-in words (review of a part)
  var READING = 'Reading the changes…';   // stand-in words (review of a part)
  var FAILED = 'The changes could not be read just now.';   // stand-in words (review of a part)
  var NO_AGENT = 'No agent with this number here.';   // stand-in words (review of a part)
  var NOT_READ = 'The review could not be read just now.';   // stand-in words (review of a part)
  var RUNNING_NOTE = 'Its changes show here once it ends: the run saves its work when the agent stops.';   // stand-in words (review of a part)
  var NO_FILES = 'No file has changed yet.';   // stand-in words (review of a part)
  var MERGED_ELSEWHERE = 'It was merged already, so its changes are not shown here.';   // stand-in words (review of a part)
  var NOT_MERGED = 'It was not merged.';   // stand-in words (review of a part)

  var S = null;                  // the shown screen's state; null when it is not shown

  function fresh() {
    return { ans: null, noProject: null, loaded: false, bad: false, merging: {}, mergeErr: {},
      diff: null, diffKey: null, diffState: null, diffFail: false, parsed: null };
  }

  // ---- small helpers ----
  function oneLine(t) { return String(t == null ? '' : t).replace(/[\u0000-\u001f\u007f]+/g, ' '); }
  function refusal(r) {   // a server refusal as one plain line
    var b = r && r.body;
    if (b && (b.reason || b.headline)) return String(b.reason || b.headline);
    return 'The server answered ' + (r ? r.status : 'nothing') + '.';
  }
  function numWord(n) { return n >= 0 && n < NUMBERS.length ? NUMBERS[n] : String(n); }
  function lowerFirst(t) { t = String(t || ''); return t.charAt(0).toLowerCase() + t.slice(1); }
  function agents() { return (S && S.ans && S.ans.agents) || []; }
  function agentByKey(key) {
    var out = null;
    agents().forEach(function (a) { if (a.key === key) out = a; });
    return out;
  }
  function keyOf(ctx) {   // "<run>/<n>" for #/review/<run>/<n>[/code], else null
    var p = (ctx && ctx.params) || [];
    return p.length >= 2 ? p[0] + '/' + p[1] : null;
  }
  function openedOf(ctx) { return !!(ctx && ctx.params && ctx.params[2] === 'code'); }
  function codeHref(ctx) { return App.reviewHref(ctx.params[0], ctx.params[1]) + '/code'; }
  function rootOf() {   // the screen the person came from: Agents (only with orchestrator_decides off), else AI helpers
    return App.cameFrom && App.cameFrom() === 'agents' && !App.switchOn('orchestrator_decides') ? { nav: 'agents', href: '#/agents', label: 'Agents' } :
      { nav: 'helpers', href: '#/helpers', label: App.switchOn && App.switchOn('tabs_seven') ? 'Agents' : 'AI helpers' };   // stand-in words (review of a part)
  }
  function review() { return S && S.diff && S.diff.review ? S.diff.review : null; }
  function promisesOf(r) { return r && r.promises ? r.promises : []; }
  function nameOf(a) { var r = review(); return oneLine((r && r.name) || (a && (a.program_name || a.program)) || ''); }
  function programOf(a) { return oneLine(a ? (a.program_name || a.program) : ''); }
  function partTitleOf(a) {
    var d = S && S.diff;
    return oneLine(d && d.part && d.part.title != null ? d.part.title : (a && a.part ? a.part.title : ''));
  }

  // ---- the answer ----
  function takeAnswer(res) {
    if (!S) return;
    var b = res && res.body;
    if (res.status === 200 && b && b.ok) {
      S.ans = b; S.noProject = null; S.loaded = true;
      (b.agents || []).forEach(function (a) { if (a.merge && a.merge.state === 'done') delete S.merging[a.key]; });
    } else if (res.status === 409 && b && b.reason) {
      S.ans = null; S.noProject = String(b.reason); S.loaded = true;
    } else if (!S.loaded) S.bad = true;   // any other answer keeps the last good one; before one, the screen says so
  }
  function poll(mounted) {
    fetch('/api/agents', { cache: 'no-store' }).then(function (r) {
      return r.json().then(function (b) { return { status: r.status, body: b }; });
    }).then(function (res) {
      if (S !== mounted) return;
      takeAnswer(res);
      App.redraw();
    }).catch(function () {
      if (S === mounted && !S.loaded) { S.bad = true; App.redraw(); }   // later failures keep the last good answer
    }).then(function () {
      if (S === mounted) setTimeout(function () { poll(mounted); }, EVERY_MS);
    });
  }

  // what the review depends on besides the agent's state: its merge (which decides whether the tests passed)
  function mergeSig(a) {
    var m = a && a.merge;
    return m ? JSON.stringify([m.state, m.merged, m.tests_passed, m.reason, m.at]) : '';
  }
  // the diff of the shown agent: asked once on entering and again when the agent's state or its merge changes
  function ensureDiff(ctx) {
    var key = keyOf(ctx);
    if (!S || !key) { if (S) { S.diffKey = null; S.diff = null; S.parsed = null; S.diffFail = false; S.diffState = null; } return; }
    if (!S.loaded) return;   // the first answer says which agent this is
    var a = agentByKey(key), st = a ? a.state + '|' + mergeSig(a) : null;
    if (S.diffKey === key && (!a || S.diffState === st)) return;
    var first = S.diffKey !== key;
    S.diffKey = key; S.diffState = st;
    if (first) { S.diff = null; S.parsed = null; S.diffFail = false; }
    var mounted = S, p = ctx.params;
    App.get('/api/agents/' + encodeURIComponent(p[0]) + '/' + encodeURIComponent(p[1]) + '/diff').then(function (d) {
      if (S !== mounted || S.diffKey !== key) return;
      S.diff = d; S.parsed = null; S.diffFail = false;
      App.redraw();
    }, function () {
      if (S !== mounted || S.diffKey !== key) return;
      S.diffFail = true;
      App.redraw();
    });
  }

  // ---- the sentences ----
  function counts(promises) {
    var c = {};
    promises.forEach(function (p) { var s = STATE_WORDS[p.state] ? p.state : 'not-checked'; c[s] = (c[s] || 0) + 1; });
    return c;
  }
  // "It promised three things, and all three are checked and passing." and its kin, from the promises' states only
  function promiseLine(promises, ended) {
    var n = promises.length;
    if (!n) return ended ? 'Its part had no promises written down, so nothing was checked against them.' :   // stand-in words (review of a part)
      'Its part has no promises written down, so nothing is checked against them.';   // stand-in words (review of a part)
    var things = n === 1 ? 'one thing' : numWord(n) + ' things';
    if (!ended) return 'It promised ' + things + '; ' + (n === 1 ? 'it is' : 'they are') + ' checked when it ends.';   // stand-in words (review of a part)
    var c = counts(promises), present = ORDER.filter(function (s) { return c[s]; });
    if (present.length === 1) {
      var w = STATE_WORDS[present[0]].said, join = present[0] === 'passing' ? ', and ' : ': ';
      if (n === 1) return 'It promised one thing' + join + 'it is ' + w + '.';   // stand-in words (review of a part)
      return 'It promised ' + things + join + (n === 2 ? 'both' : 'all ' + numWord(n)) + ' are ' + w + '.';   // stand-in words (review of a part)
    }
    return 'It promised ' + things + ': ' + present.map(function (s) {
      return numWord(c[s]) + (c[s] === 1 ? ' is ' : ' are ') + STATE_WORDS[s].said;
    }).join(', ') + '.';   // stand-in words (review of a part)
  }
  function headLine(a, r, title) {   // the bold sentence and the promise sentence, in that order
    var name = nameOf(a), t = oneLine(title), promises = promisesOf(r);
    var ended = r ? !!r.ended : !!(a && a.state !== 'running');
    var bold;
    if (!ended) bold = name + ' is working on ' + t + '.';   // stand-in words (review of a part)
    else if (r && r.finished) bold = name + ' finished ' + t + '.';   // stand-in words (review of a part)
    else {
      var why = oneLine(a && a.state_text ? a.state_text : '').replace(/[.\s]+$/, '');
      bold = name + ' stopped on ' + t + (why ? ': ' + lowerFirst(why) : '') + '.';   // stand-in words (review of a part)
    }
    return { bold: bold, rest: r ? promiseLine(promises, ended) : '' };
  }
  function passingLabel(promises) {   // the opened view's label over the promises
    var n = promises.length, p = counts(promises).passing || 0;
    if (!n) return '';
    if (p === n) return 'Promised, all checked and passing';   // stand-in words (review of a part)
    if (n === 1) return 'Promised: one thing';   // stand-in words (review of a part)
    return 'Promised: ' + (p ? numWord(p) : 'none') + ' of ' + numWord(n) + ' checked and passing';   // stand-in words (review of a part)
  }
  // a merge reason for the closed view: cut at "(see ...)" or at the first path-like token, trailing punctuation tidied
  function plainReason(t) {
    t = oneLine(t);
    var cut = t.search(/\s*\((?:see|in)\b/i);
    if (cut >= 0) t = t.slice(0, cut);
    var words = t.split(/(\s+)/), out = '';
    for (var i = 0; i < words.length; i++) {
      if (/[\/\\`]|\w\.[A-Za-z0-9]{1,5}\b/.test(words[i])) break;
      out += words[i];
    }
    out = out.replace(/[\s:;,(\-\u2013\u2014]+$/, '').replace(/\b(?:in|on|at|for|of|see|from|to|and|or|by)$/i, '').replace(/[\s:;,(\-\u2013\u2014]+$/, '');
    if (!out) return NOT_MERGED;
    return /[.!?]$/.test(out) ? out : out + '.';
  }
  function pillHtml(state) {
    var w = STATE_WORDS[state] || STATE_WORDS['not-checked'];
    return '<span class="rv-pill rv-' + w.dot + '"><span class="dot ' + (w.dot === 'hollow' ? 'hollow' : w.dot) + '"></span>' + esc(w.pill) + '</span>';
  }

  // ---- the diff, cleaned of git's header lines ----
  // a git-quoted name ("caf\303\251.js"): the escapes undone, the bytes read as UTF-8
  function unquote(q) {
    var out = '', esc1 = { n: 10, t: 9, r: 13, b: 8, f: 12, a: 7, v: 11 };
    function pct(b) { return '%' + (b < 16 ? '0' : '') + b.toString(16); }
    for (var i = 0; i < q.length; i++) {
      var c = q.charAt(i);
      if (c !== '\\') { out += /[\uD800-\uDBFF]/.test(c) && i + 1 < q.length ? encodeURIComponent(c + q.charAt(++i)) : /[\uD800-\uDFFF]/.test(c) ? c : encodeURIComponent(c); continue; }
      var d = q.charAt(i + 1);
      if (/[0-7]/.test(d)) {
        var o = /^[0-7]{1,3}/.exec(q.slice(i + 1))[0];
        out += pct(parseInt(o, 8) & 255); i += o.length;
      } else {
        out += esc1[d] != null ? pct(esc1[d]) : encodeURIComponent(d);
        i += 1;
      }
    }
    try { return decodeURIComponent(out); } catch (e) { return q; }   // bytes that are not UTF-8 stay as written
  }
  function quotedName(rest) {   // the name in `"..."` (git quotes a name with odd characters), else null
    var m = /^"((?:[^"\\]|\\.)*)"$/.exec(rest);
    return m ? unquote(m[1]) : null;
  }
  function parseDiff(text) {
    var files = [], f = null, o = 0, n = 0, inHunk = false;
    String(text == null ? '' : text).split('\n').forEach(function (l) {
      var m;
      if (l.indexOf('diff --git ') === 0) {
        m = / "b\/((?:[^"\\]|\\.)*)"$/.exec(l);   // a quoted name: git writes "b/..." with escapes
        var quoted = m ? unquote(m[1]) : null;
        if (!m) m = / b\/(.*)$/.exec(l);
        f = { path: quoted != null ? quoted : m ? m[1] : l.slice(11), isNew: false, deleted: false, binary: false, added: 0, removed: 0, rows: [] };
        files.push(f); inHunk = false;
        return;
      }
      if (!f) return;
      if (!inHunk) {   // the header lines: only a few matter, none is shown
        if (l.indexOf('new file mode') === 0) f.isNew = true;
        else if (l.indexOf('deleted file mode') === 0) f.deleted = true;
        else if (l.indexOf('Binary files') === 0) f.binary = true;
        else if (l.indexOf('rename to ') === 0) { var qn = quotedName(l.slice(10)); f.path = qn != null ? qn : l.slice(10); }
        else if (l.indexOf('@@') === 0) inHunk = true;
        else return;
        if (!inHunk) return;
      }
      if (l.indexOf('@@') === 0) {
        m = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@ ?(.*)$/.exec(l);
        o = m ? parseInt(m[1], 10) : 0; n = m ? parseInt(m[2], 10) : 0;
        f.rows.push({ k: 'gap', ctx: m ? m[3] : '' });
        return;
      }
      var c = l.charAt(0);
      if (c === '+') { f.rows.push({ k: 'add', n: n++, t: l.slice(1) }); f.added++; }
      else if (c === '-') { f.rows.push({ k: 'del', n: o++, t: l.slice(1) }); f.removed++; }
      else if (c === ' ') { f.rows.push({ k: 'ctx', n: n++, t: l.slice(1) }); o++; }
      // a "\ No newline at end of file" line and the empty end of the text are left out
    });
    return files;
  }
  function parsedFiles() {
    if (!S.parsed) S.parsed = parseDiff(S.diff && S.diff.diff);
    return S.parsed;
  }
  // one block per file the server names, in its order, with the lines parsed from the text; then any file only the text has
  function blocks() {
    var d = S.diff, parsed = parsedFiles(), by = {}, used = {}, out = [];
    parsed.forEach(function (f) { by[f.path] = f; });
    (d.files || []).forEach(function (sf) {
      var p = by[sf.path];
      if (p) used[sf.path] = true;
      out.push({ path: sf.path, isNew: !!(p && p.isNew), added: sf.added, removed: sf.removed, rows: p ? p.rows : [], binary: !!(p && p.binary) });
    });
    parsed.forEach(function (p) { if (!used[p.path] && !(d.files || []).length) out.push(p); });
    return out;
  }
  function fileHtml(b) {
    var i = b.path.lastIndexOf('/'), dir = i >= 0 ? b.path.slice(0, i + 1) : '', name = i >= 0 ? b.path.slice(i + 1) : b.path;
    var h = '<div class="rv-file"><div class="rv-fh"><span class="rv-fp"><span class="rv-dir">' + esc(oneLine(dir)) + '</span>' + esc(oneLine(name)) + '</span>' +
      (b.isNew ? '<span class="rv-new">new</span>' : '') +
      (b.added ? '<span class="rv-stat rv-add">+' + esc(b.added) + '</span>' : '') + (b.removed ? '<span class="rv-stat rv-del">−' + esc(b.removed) + '</span>' : '') + '</div><div class="rv-code">';
    if (b.binary) h += '<div class="rv-cl rv-h"><span class="rv-n"></span><span class="rv-m"></span><span>Not a text file.</span></div>';   // stand-in words (review of a part)
    b.rows.forEach(function (r) {
      if (r.k === 'gap') h += '<div class="rv-cl rv-h"><span class="rv-n"></span><span class="rv-m"></span><span>⋯' + (r.ctx ? ' ' + esc(oneLine(r.ctx)) : '') + '</span></div>';
      else h += '<div class="rv-cl' + (r.k === 'add' ? ' rv-a' : r.k === 'del' ? ' rv-d' : '') + '"><span class="rv-n">' + esc(r.n) + '</span><span class="rv-m">' +
        (r.k === 'add' ? '+' : r.k === 'del' ? '-' : '') + '</span><span>' + esc(r.t) + '</span></div>';
    });
    return h + '</div></div>';
  }
  function totals(bl) {
    var d = S.diff, add = 0, del = 0;
    bl.forEach(function (b) { add += b.added || 0; del += b.removed || 0; });
    return { files: (d.files || []).length || bl.length, added: add, removed: del };
  }

  // ---- merge (the Agents card's own, moved here with its words) ----
  function mergeLabel() {
    var d = S && S.diff;
    return d && d.against === 'main' ? 'Merge into main' : 'Merge into tonight’s work';   // stand-in words (review of a part)
  }
  function mergeHtml(a, small) {
    var key = a.key, m = a.merge, sz = small ? ' rv-tbm' : '', h = '<span class="rv-merge">';
    if ((m && m.state === 'running') || S.merging[key]) {
      h += '<span class="btn' + sz + ' off">Merging…</span>';
    } else if (m && m.state === 'done' && m.merged) {
      h += U.pill('go', 'Merged');
    } else {
      if (m && m.state === 'done') h += '<span class="rv-why attn">' + esc(small ? oneLine(m.reason || NOT_MERGED) : plainReason(m.reason || NOT_MERGED)) + '</span>';
      if (a.can_merge) h += '<span class="btn pri' + sz + '" data-rv="merge" data-key="' + esc(key) + '">' + mergeLabel() + '</span>';
      else {
        h += '<span class="btn pri' + sz + ' off">' + mergeLabel() + '</span>';
        if (a.merge_why_not && !(m && m.state === 'done')) h += '<span class="rv-why t3">' + esc(oneLine(a.merge_why_not)) + '</span>';
      }
    }
    if (S.mergeErr[key]) h += '<span class="rv-why attn">' + esc(oneLine(S.mergeErr[key])) + '</span>';
    return h + '</span>';
  }
  function doMerge(key) {
    if (S.merging[key]) return;
    var a = agentByKey(key);
    if (!a) return;
    delete S.mergeErr[key];
    S.merging[key] = true;
    var mounted = S;
    App.post('/api/agents/' + encodeURIComponent(a.run) + '/' + encodeURIComponent(a.n) + '/merge', {}).then(function (r) {
      if (S !== mounted) return;
      if (!(r.status === 202 && r.body && r.body.ok)) { delete S.merging[key]; S.mergeErr[key] = refusal(r); }
      App.redraw();
    }, function () {
      if (S !== mounted) return;
      delete S.merging[key]; S.mergeErr[key] = 'The server could not be reached.';
      App.redraw();
    });
    App.redraw();
  }

  // ---- the closed view ----
  function whoHtml(a) {
    var r = review(), name = nameOf(a), laptop = r && r.laptop ? oneLine(r.laptop) : '';
    var on = laptop ? ' on ' + esc(laptop) + '’s laptop' : '';   // stand-in words (review of a part)
    if (!(r && r.name)) return '<span class="av">' + esc(U.first(name)) + '</span><span>' + esc(programOf(a)) + on + '</span>';   // no session name: the program once
    return '<span class="av">' + esc(U.first(name)) + '</span><span><b>' + esc(name) + '</b>, ' + esc(programOf(a)) + on + '</span>';
  }
  function closedHtml(ctx, a) {
    var r = review(), title = partTitleOf(a), d = S.diff;
    var h = '<div class="rv-closed"><div class="rv-top"><div class="rv-headl"><div class="rv-rt d-title">' + esc(title) + '</div>';
    if (a) {
      var hl = headLine(a, r, title);
      h += '<div class="rv-big"><b>' + esc(hl.bold) + '</b>' + (hl.rest ? ' ' + esc(hl.rest) : '') + '</div><div class="rv-who">' + whoHtml(a) + '</div>';
    }
    h += '</div>' + (a ? '<div class="rv-mg">' + mergeHtml(a, false) + '</div>' : '') + '</div>';
    if (!d) {
      h += '<div class="note">' + esc(S.diffFail ? (a ? FAILED : NO_AGENT) : READING) + '</div>';
      return h + '</div>';
    }
    var ps = promisesOf(r);
    if (ps.length) {
      h += '<div class="rv-proms">';
      ps.forEach(function (p) { h += '<div class="rv-prom"><div class="rv-pt">' + esc(oneLine(p.text)) + '</div>' + pillHtml(p.state) + '</div>'; });
      h += '</div>';
    }
    var running = !!(a && a.state === 'running'), nf = (d.files || []).length, elsewhere = !!(r && r.merged_elsewhere);
    var ch = ((r && r.changed) || []).filter(function (t) { return oneLine(t).trim() !== ''; });
    if (elsewhere || (running && !nf)) ch = [];   // nothing true to say yet, or nothing shown of a branch merged by something else
    if (ch.length) {
      h += '<div class="rv-chg"><div class="rv-lab">What it changed</div><ul>';   // stand-in words (review of a part)
      ch.forEach(function (t) { h += '<li>' + esc(oneLine(t)) + '</li>'; });
      h += '</ul></div>';
    }
    h += '<div class="rv-foot"><span class="rv-open" data-go="' + esc(codeHref(ctx)) + '" role="link" tabindex="0">See the code changes' +
      ico('<path d="M5.5 3.5L9 7l-3.5 3.5"/>') + '</span>' +   // stand-in words (review of a part)
      '<span>' + (elsewhere ? MERGED_ELSEWHERE : nf ? (nf === 1 ? '1 file' : nf + ' files') + ', nothing else touched.' : (running ? 'No file has changed yet.' : 'No file was changed.')) + '</span></div>';   // stand-in words (review of a part)
    return h + '</div>';
  }

  // ---- the opened view ----
  function openedHtml(ctx, a) {
    var r = review(), title = partTitleOf(a), d = S.diff, ps = promisesOf(r);
    var left = '<div class="rv-l"><span class="rv-back" data-go="' + esc(App.reviewHref(ctx.params[0], ctx.params[1])) + '">' +
      ico('<path d="M8.5 3.5L5 7l3.5 3.5"/>') + 'Back to the summary</span><div class="rv-rt d-title">' + esc(title) + '</div>';   // stand-in words (review of a part)
    if (ps.length) {
      left += '<div class="rv-lab">' + esc(passingLabel(ps)) + '</div>';
      ps.forEach(function (p) {
        var w = STATE_WORDS[p.state] || STATE_WORDS['not-checked'];
        left += '<div class="rv-pr"><span class="rv-pt">' + esc(oneLine(p.text)) + '</span>' +
          (p.test ? '<span class="rv-testn">' + esc(oneLine(p.test)) + '</span>' : '<span class="rv-testn rv-words">' + esc(w.pill) + '</span>') + '</div>';
      });
    } else if (r) left += '<div class="note">' + esc(r.ended ? 'Its part had no promises written down.' : 'Its part has no promises written down.') + '</div>';   // stand-in words (review of a part)
    if (a) {
      var on = r && r.laptop ? ' on ' + esc(oneLine(r.laptop)) + '’s laptop' : '';   // stand-in words (review of a part)
      left += '<div class="rv-lab rv-gap">Built by</div><div class="rv-agent"><span class="av">' + esc(U.first(nameOf(a))) + '</span>' +
        (r && r.name ? '<div><b>' + esc(nameOf(a)) + '</b><div class="rv-s">' + esc(programOf(a)) + on + '</div></div>' :
          '<div><b>' + esc(programOf(a)) + on + '</b></div>') + '</div>';
    }
    left += '</div>';
    var right = '<div class="rv-r">';
    if (d) {
      var bl = blocks(), t = totals(bl);
      right += '<div class="rv-filesbar"><span class="rv-t">' + (t.files === 1 ? '1 file' : t.files + ' files') + '</span><span class="rv-stat rv-add">+' + esc(t.added) + '</span><span class="rv-stat rv-del">−' + esc(t.removed) + '</span><span class="grow"></span>' +
        '<span class="rv-mono" title="' + esc(oneLine(d.branch) + (d.against ? ' against ' + oneLine(d.against) : '')) + '">' + esc(oneLine(d.branch)) + (d.against ? ' against ' + esc(oneLine(d.against)) : '') + '</span></div>';   // stand-in words (review of a part)
      if (a && a.state === 'running' && !(d.files || []).length) right += '<div class="note">' + esc(RUNNING_NOTE) + '</div>';
      else if (r && r.merged_elsewhere && !bl.length) right += '<div class="note">' + esc(MERGED_ELSEWHERE) + '</div>';
      else if (!bl.length) right += '<div class="note">' + esc(NO_FILES) + '</div>';
      else bl.forEach(function (b) { right += fileHtml(b); });
      if (d.cut) right += '<div class="note rv-cut">' + esc(CUT_NOTE) + '</div>';
    } else right += '<div class="note">' + esc(S.diffFail ? (a ? FAILED : NO_AGENT) : READING) + '</div>';
    return '<div class="rv-opened">' + left + right + '</div></div>';
  }

  // ---- the page ----
  function html(ctx) {
    if (!S.loaded) return S.bad ? '<div class="rv-wrap"><div class="rv-noproj note">' + esc(NOT_READ) + '</div></div>' : '';
    if (S.noProject) return '<div class="rv-wrap"><div class="rv-noproj note">' + esc(oneLine(S.noProject)) + '</div></div>';
    var key = keyOf(ctx);
    if (!key) return '<div class="rv-wrap"><div class="rv-noproj note">' + esc(NO_AGENT) + '</div></div>';
    var a = agentByKey(key);
    if (!a && !S.diff && !S.diffFail) return '<div class="rv-wrap"><div class="rv-noproj note">' + esc(READING) + '</div></div>';
    return '<div class="rv-wrap">' + (openedOf(ctx) ? openedHtml(ctx, a) : closedHtml(ctx, a)) + '</div>';
  }

  var SCROLLS = ['.rv-closed', '.rv-l', '.rv-r'];
  function draw(el, ctx) {
    ensureDiff(ctx);
    var out = html(ctx);
    if (el._html === out) return;
    var saved = {};
    if (el.querySelector) SCROLLS.forEach(function (sel) { var n = el.querySelector(sel); if (n && n.scrollTop) saved[sel] = n.scrollTop; });
    U.setHtml(el, out);
    if (!el.querySelector) return;
    SCROLLS.forEach(function (sel) { if (saved[sel]) { var n = el.querySelector(sel); if (n) n.scrollTop = saved[sel]; } });
  }

  function onClick(e) {
    if (!S) return;
    var n = e.target && e.target.closest ? e.target.closest('[data-rv]') : null;
    if (n && n.getAttribute('data-rv') === 'merge') doMerge(n.getAttribute('data-key'));
  }

  var listeners = null;
  function topbar(ctx) {
    var key = keyOf(ctx), root = rootOf(), a = key && S ? agentByKey(key) : null;
    var crumb = '<div class="crumb"><span class="rv-up" data-go="' + esc(root.href) + '">' + esc(root.label) + '</span>';
    if (key) {
      crumb += '<span class="sep">/</span><span class="rv-up">' + esc(nameOf(a) || key) + '</span><span class="sep">/</span><span>' + esc(partTitleOf(a) || key) + '</span>';
    }
    crumb += '</div><span class="grow"></span>';
    return crumb + (key && a && openedOf(ctx) && S && S.loaded ? mergeHtml(a, true) : '');
  }
  var def = {
    built: true,
    topbar: topbar,
    mount: function (el) {
      S = fresh();
      listeners = [['click', onClick]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
      poll(S);
    },
    draw: function (el, ctx) { if (S) draw(el, ctx); },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      S = null;
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    promiseLine: promiseLine, parseDiff: parseDiff
  };
  Object.defineProperty(def, 'nav', { get: function () { return rootOf().nav; }, enumerable: true });   // the root's row is lit
  App.screen('review', def);
})();
