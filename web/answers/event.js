/* The event answer of the browser replay page (kept for its parity and story tests, not part of the judges' path): RelateAnswers.event(ctx, idea) gives what
   `GET /api/event?idea=` gives a visitor with no person and no project folder, from the replayed
   database. A classic script: it sets window.RelateAnswers.event (module.exports when node loads it).
   A port of `PageData.event` and what it reaches in `eventstate.py`, `demostate.py` (the reads and
   the steps' states), `sorting.py` (the live spread) and `labels.read_log`, and `researchstate.read_line_kinds` (the `line_kinds` of the answer). ctx is
   {rows, entries, now, copy, kinds, queries} (web/replay.js). Python's wall clock is `ctx.now`.
   Not ported, because a visitor has none: the project folder (file times), the person, the pasted
   pages in `sources/` (so every source says `saved: false`). */
(function (root) {
  'use strict';

  var RelateAnswers = root.RelateAnswers = root.RelateAnswers || {};

  // ---- errors ----------------------------------------------------------------------------

  // `eventstate.EventStateError`: `status` is the page's code for it (404 or 422)
  function EventStateError(message, status) {
    var e = new Error(message);
    e.name = 'EventStateError';
    e.status = status === undefined ? 422 : status;
    return e;
  }

  // ---- Cypher texts that are not in queries.json ------------------------------------------
  // Each is copied word for word from the Python constant named beside it; the parity test
  // (tests/test_web_event.py) holds every one equal to it.

  var T = {
    // event.CURRENT_EVENTS
    CURRENT_EVENTS: 'MATCH (e:Event) WHERE NOT EXISTS { MATCH (:Event)-[:SUPERSEDES]->(e) } ' +
      'RETURN e.id AS id, e.at AS at',
    // event.CURRENT_ANSWERS
    CURRENT_ANSWERS: 'MATCH (a:Answers)-[:ANSWERS_IDEA]->(:Idea {id: $i}) ' +
      'WHERE NOT EXISTS { MATCH (:Answers)-[:SUPERSEDES]->(a) } RETURN a.id AS id, a.at AS at',
    // demo.CURRENT_DEMOS
    CURRENT_DEMOS: 'MATCH (d:Demo)-[:OF]->(:Idea {id: $i}) ' +
      'WHERE NOT EXISTS { MATCH (:Demo)-[:REPLACES]->(d) } RETURN d.id AS id, d.at AS at',
    // demostate.IDEAS
    IDEAS: 'MATCH (i:Idea) RETURN i.id AS id, i.title AS title ORDER BY id',
    // demostate.IDEA_VERSIONS
    IDEA_VERSIONS: 'MATCH (v:Version)-[:OF]->(:Idea {id: $i}) WHERE NOT EXISTS { MATCH (:Version)-[:REPLACES]->(v) } ' +
      'RETURN v.id AS id ORDER BY id',
    // researchstate._LINE_TAGS
    LINE_TAGS: 'MATCH (k:LineKinds)-[:TAGS]->(e:Event {id: $e}) RETURN k.line_kinds AS text, k.at AS at ORDER BY at DESC',
    // demostate.DEMO_FACTS
    DEMO_FACTS: 'MATCH (d:Demo {id: $d}) OPTIONAL MATCH (d)-[:SIGNED_BY]->(p:Person) ' +
      'RETURN d.id AS id, d.at AS at, d.deadline AS deadline, d.order AS ord, p.name AS signer',
    // demostate.DEMO_STEPS
    DEMO_STEPS: 'MATCH (s:DemoStep)-[:STEP_OF]->(:Demo {id: $d}) OPTIONAL MATCH (s)-[:SHOWS]->(c:Choice) ' +
      'RETURN s.id AS id, s.title AS text, c.id AS part, c.title AS part_title ORDER BY id, part',
    // demostate.TEST_RUNS
    TEST_RUNS: 'MATCH (t:TestRun)-[:OF]->(s:DemoStep) WHERE s.id IN $steps ' +
      'RETURN t.id AS id, s.id AS step, t.at AS at, t.result AS result, t.commit AS commit, t.dirty AS dirty, ' +
      't.seconds AS seconds, t.exit_code AS exit_code, t.output AS output ORDER BY id',
    // demostate.RUNS
    RUNS: 'MATCH (r:Run)-[:OF]->(s:DemoStep) WHERE s.id IN $steps OPTIONAL MATCH (r)-[:SIGNED_BY]->(p:Person) ' +
      'RETURN r.id AS id, r.at AS at, s.id AS step, p.name AS signer ORDER BY id',
    // demostate.NEEDS_OUT
    NEEDS_OUT: 'MATCH (x:Choice)-[:NEEDS]->(y:Choice) WHERE x.id IN $frontier ' +
      'RETURN DISTINCT y.id AS id, y.title AS title, x.id AS parent ORDER BY id, parent',
    // demostate.UP_STEP
    UP_STEP: 'MATCH (c:Choice)-[:PART_OF]->(p:Choice) WHERE c.id IN $frontier ' +
      'RETURN DISTINCT p.id AS id, p.title AS title, c.id AS parent ORDER BY id, parent',
    // demostate.DROPPED_BY
    DROPPED_BY: 'MATCH (v:Version)-[:DROPS]->(d:Choice) WHERE d.id IN $ids OPTIONAL MATCH (v)-[:SIGNED_BY]->(p:Person) ' +
      'RETURN d.id AS part, v.id AS version, v.at AS at, p.name AS signer ORDER BY part, at, version',
    // demostate.EVENT_DEADLINE
    EVENT_DEADLINE: 'MATCH (e:Event {id: $e}) RETURN e.id AS id, e.name AS name, e.deadline AS deadline, ' +
      'e.deadline_words AS words',
    // demostate.PART_TITLES
    PART_TITLES: 'MATCH (c:Choice) WHERE c.id IN $ids RETURN c.id AS id, c.title AS title',
    // demostate.FILE_PATHS
    FILE_PATHS: 'MATCH (f:File) WHERE f.id IN $ids RETURN f.id AS id, f.path AS path',
    // demostate.WORK_TITLES
    WORK_TITLES: 'MATCH (w:Work) WHERE w.id IN $ids RETURN w.id AS id, w.title AS title',
    // demostate.AGENT_NAMES
    AGENT_NAMES: 'MATCH (a:Agent) WHERE a.id IN $ids RETURN a.id AS id, a.name AS name'
  };

  // `eventstate.WALKS` names (the text of each is in queries.json under `eventstate`)
  var WALK_WHAT = {
    EVENT_FACTS: 'the current event',
    EVENT_LINES: "the event's scoring lines",
    EVENT_ITEMS: "the event's required items",
    ANSWERS_FACTS: "the idea's current answers list",
    LINE_WALK: 'the walk: which parts answer which scoring line',
    ITEM_WALK: 'the walk: which demo steps show which required item',
    LIVE_PARTS: "the parts live under the idea's current versions",
    CUT_OF: 'who cut a part that no longer counts'
  };

  // the constants of `demostate.READ_QUERIES` that a visitor's answer reaches, by Python name
  // (`eventstate._WHAT` turns each name into words)
  var READ_NAMES = ['CURRENT_EVENTS', 'EVENT_DEADLINE', 'IDEAS', 'IDEA_VERSIONS', 'CURRENT_DEMOS', 'DEMO_FACTS',
    'DEMO_STEPS', 'RUNS', 'LIVE_STEP', 'NESTED_STEP', 'NEEDS_OUT', 'UP_STEP', 'DROPPED_BY', 'PART_TITLES',
    'FILE_PATHS', 'WORK_TITLES', 'AGENT_NAMES', 'TEST_RUNS'];

  // `eventstate.CANNOT_SEE`
  var CANNOT_SEE = [
    'Whether a part really answers a line, or a step really shows an item: a mark says what the ' +
      'person who made it thinks.',
    'Whether the words of a line or an item are on the event\'s page: that is checked when the draft ' +
      'is made, against the paste the laptop saved.',
    'A part that is live under the idea but has no mark: it answers nothing, whatever it is for.',
    'Whether the demo still works: a step\'s state is the demo check\'s (docs/demo-check.md), with what ' +
      'that cannot see.'
  ];
  // `eventstate.OTHER_SOURCES`
  var OTHER_SOURCES = ['the pasted pages named in the event\'s sources are not read: the event keeps their ' +
    'address, date read and sha256 only'];

  // `demostate` states and words
  var BROKEN = 'broken by a cut', NEVER_RUN = 'never run', WORKED = 'worked', RUN_AGAIN = 'run it again';
  var TEST_FAILED = 'broken (test failed)';   // only with the demo tests on
  var TEST_AGAIN_KINDS = ['part dropped', 'part added', 'need added'];   // the signed changes a test result is checked against
  var TESTS_CANNOT_SEE = [   // demostate.TESTS_CANNOT_SEE
    'A test says what its command returned on that laptop\'s checkout at that commit, and no more: it is only as ' +
      'good as the test.',
    'A result from another laptop was run on that laptop\'s checkout, which this laptop cannot see.',
    'Uncommitted work, and work in a commit whose files no task recorded under the step, does not mark a step ' +
      'to test again.',
    'A program on a laptop that can reach that laptop\'s All-Nighter can record a result it did not get, as for ' +
      'every helper record.'
  ];
  // demostate._TEST_COMMIT, _TEST_EXIT, _TEST_SECONDS, _TEST_ANSI, _TEST_CONTROL
  var TEST_COMMIT = /^[0-9a-f]{4,64}$/, TEST_EXIT = /^-?[0-9]{1,4}$/;
  var TEST_SECONDS = /^(?=[0-9.]{1,10}$)(?=.*[0-9])[0-9]*\.?[0-9]*$/;
  var TEST_ANSI = /\x1b\[[0-9;?]*[A-Za-z]/g, TEST_CONTROL = /[\x00-\x08\x0b-\x1f\x7f]/g;
  var LOG_SOURCE = 'the change log';
  var MAX_NEEDS_STEPS = 10000;          // sorting.MAX_NEEDS_STEPS
  var TAKEN = ['own', 'received'];      // labels._TAKEN

  // ---- small helpers that stand for Python's -----------------------------------------------

  // Python's `<` on strings, numbers and (nested) tuples
  function lt(a, b) {
    if (Array.isArray(a) && Array.isArray(b)) {
      for (var i = 0; i < Math.min(a.length, b.length); i++) {
        if (lt(a[i], b[i])) return true;
        if (lt(b[i], a[i])) return false;
      }
      return a.length < b.length;
    }
    return a < b;
  }
  function cmp(a, b) { return lt(a, b) ? -1 : lt(b, a) ? 1 : 0; }
  // Python's `sorted(strings)`
  function sortedStrings(xs) { return xs.slice().sort(cmp); }
  function sortedBy(xs, key) {   // stable, by a tuple key
    return xs.map(function (x) { return [key(x), x]; })
      .sort(function (p, q) { return cmp(p[0], q[0]); })
      .map(function (p) { return p[1]; });
  }
  function uniq(xs) { return Array.from(new Set(xs)); }   // set(xs) before sorted()
  function copy(row) { return Object.assign({}, row); }   // Python's dict(row)

  function pyStr(s) {   // json.dumps of a string, ensure_ascii
    var out = '"';
    for (var i = 0; i < s.length; i++) {
      var c = s.charCodeAt(i), ch = s.charAt(i);
      if (ch === '"') out += '\\"';
      else if (ch === '\\') out += '\\\\';
      else if (ch === '\n') out += '\\n';
      else if (ch === '\r') out += '\\r';
      else if (ch === '\t') out += '\\t';
      else if (ch === '\b') out += '\\b';
      else if (ch === '\f') out += '\\f';
      else if (c < 0x20 || c > 0x7e && c !== 0x7f) out += '\\u' + ('0000' + c.toString(16)).slice(-4);
      else out += ch;
    }
    return out + '"';
  }
  // Python's `json.dumps(x, sort_keys=True)` (the text only orders ties and keys a cache)
  function pyDumps(v) {
    if (v === null || v === undefined) return 'null';
    if (typeof v === 'boolean') return v ? 'true' : 'false';
    if (typeof v === 'number') return String(v);
    if (typeof v === 'string') return pyStr(v);
    if (Array.isArray(v)) return '[' + v.map(pyDumps).join(', ') + ']';
    return '{' + Object.keys(v).sort().map(function (k) { return pyStr(k) + ': ' + pyDumps(v[k]); }).join(', ') + '}';
  }

  // Python's `round(x)`: half to even
  function pyRound(x) {
    var f = Math.floor(x), d = x - f;
    if (d < 0.5) return f;
    if (d > 0.5) return f + 1;
    return f % 2 === 0 ? f : f + 1;
  }
  // Python's `round(x, 1)`: the exact value rounded, half to even (a tie is a quarter, x = j/4 with j odd)
  function pyRound1(x) {
    var a = Math.abs(x), r;
    if (Number.isInteger(a * 4) && (a * 4) % 2 !== 0) {
      var t = Math.floor(a * 10);
      r = (t % 2 === 0 ? t : t + 1) / 10;
    } else {
      r = Number(a.toFixed(1));
    }
    return x < 0 ? -r : r;
  }
  // Python's `f"{h:g}"` for a number under a million
  function pyG(h) { return String(Number(h.toPrecision(6))); }

  // Python's `int(text)` as `eventstate._points` uses it; the text itself when it is not a whole number
  function points(text) {
    if (typeof text === 'number') return Number.isFinite(text) ? Math.trunc(text) : text;
    if (typeof text === 'string' && /^\s*[+-]?\d+(_\d+)*\s*$/.test(text)) return parseInt(text.replace(/_/g, ''), 10);
    return text;
  }

  // Python's `json.loads(text or "[]")` for a list, [] when it is not readable
  function jsonList(text) {
    try {
      var v = JSON.parse(text || '[]');
      return Array.isArray(v) ? v : [];
    } catch (e) {
      return [];
    }
  }

  // sha256 of a string's UTF-8 bytes, a lone surrogate kept (Python's "surrogatepass"): `labels` names
  // a File that has no id in its record by the hash of its path
  function utf8Bytes(s) {
    var out = [];
    for (var i = 0; i < s.length; i++) {
      var c = s.charCodeAt(i);
      if (c >= 0xd800 && c < 0xdc00 && i + 1 < s.length) {
        var d = s.charCodeAt(i + 1);
        if (d >= 0xdc00 && d < 0xe000) { c = 0x10000 + ((c - 0xd800) << 10) + (d - 0xdc00); i++; }
      }
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xc0 | c >> 6, 0x80 | c & 63);
      else if (c < 0x10000) out.push(0xe0 | c >> 12, 0x80 | c >> 6 & 63, 0x80 | c & 63);
      else out.push(0xf0 | c >> 18, 0x80 | c >> 12 & 63, 0x80 | c >> 6 & 63, 0x80 | c & 63);
    }
    return out;
  }
  var K256 = (function () {
    var k = [], p = 2;
    function frac(x) { return Math.floor((x - Math.floor(x)) * 4294967296); }
    while (k.length < 64) {
      var prime = true;
      for (var q = 2; q * q <= p; q++) if (p % q === 0) { prime = false; break; }
      if (prime) k.push(frac(Math.cbrt(p)));
      p++;
    }
    return k;
  })();
  function sha256Hex(s) {
    var h = [], p = 2, bytes = utf8Bytes(s), i, j;
    while (h.length < 8) {
      var prime = true;
      for (var q = 2; q * q <= p; q++) if (p % q === 0) { prime = false; break; }
      if (prime) h.push(Math.floor((Math.sqrt(p) - Math.floor(Math.sqrt(p))) * 4294967296));
      p++;
    }
    var n = bytes.length;
    bytes.push(0x80);
    while (bytes.length % 64 !== 56) bytes.push(0);
    var bits = n * 8;
    for (i = 7; i >= 0; i--) bytes.push(i >= 4 ? 0 : (bits >>> (i * 8)) & 255);
    var w = new Array(64);
    function rr(x, k) { return (x >>> k) | (x << (32 - k)); }
    for (i = 0; i < bytes.length; i += 64) {
      for (j = 0; j < 16; j++) w[j] = (bytes[i + 4 * j] << 24) | (bytes[i + 4 * j + 1] << 16) | (bytes[i + 4 * j + 2] << 8) | bytes[i + 4 * j + 3];
      for (j = 16; j < 64; j++) {
        var s0 = rr(w[j - 15], 7) ^ rr(w[j - 15], 18) ^ (w[j - 15] >>> 3);
        var s1 = rr(w[j - 2], 17) ^ rr(w[j - 2], 19) ^ (w[j - 2] >>> 10);
        w[j] = (w[j - 16] + s0 + w[j - 7] + s1) | 0;
      }
      var a = h[0] | 0, b = h[1] | 0, c = h[2] | 0, d = h[3] | 0, e = h[4] | 0, f = h[5] | 0, g = h[6] | 0, hh = h[7] | 0;
      for (j = 0; j < 64; j++) {
        var S1 = rr(e, 6) ^ rr(e, 11) ^ rr(e, 25), ch = (e & f) ^ (~e & g);
        var t1 = (hh + S1 + ch + (K256[j] | 0) + w[j]) | 0;
        var S0 = rr(a, 2) ^ rr(a, 13) ^ rr(a, 22), mj = (a & b) ^ (a & c) ^ (b & c);
        var t2 = (S0 + mj) | 0;
        hh = g; g = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
      }
      h = [(h[0] + a) | 0, (h[1] + b) | 0, (h[2] + c) | 0, (h[3] + d) | 0, (h[4] + e) | 0, (h[5] + f) | 0, (h[6] + g) | 0, (h[7] + hh) | 0];
    }
    return h.map(function (x) { return ('00000000' + (x >>> 0).toString(16)).slice(-8); }).join('');
  }

  // ---- the clock (demostate.deadline_line) --------------------------------------------------

  // `demostate._epoch`: seconds since 1970 of a UTC time like 2026-12-12T02:00:00Z, or null
  function epoch(text) {
    var m = typeof text === 'string' && /^(\d{4})-(\d{1,2})-(\d{1,2})T(\d{1,2}):(\d{1,2}):(\d{1,2})Z$/.exec(text);
    if (!m) return null;
    var ms = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
    var d = new Date(ms);
    if (d.getUTCMonth() !== +m[2] - 1 || d.getUTCDate() !== +m[3] || d.getUTCHours() !== +m[4] ||
        d.getUTCMinutes() !== +m[5] || d.getUTCSeconds() !== +m[6]) return null;
    return ms / 1000;
  }

  // `demostate._as_datetime(now).timestamp()`: a UTC time as text; the real time when null
  function nowSeconds(now) {
    if (now === null || now === undefined) return Date.now() / 1000;
    var e = epoch(now);
    if (e === null) throw new Error('the time ' + now + ' is not a UTC time like 2026-11-26T12:00:00Z');
    return e;
  }

  // `demostate._span`
  function span(minutes) {
    if (minutes < 1) return 'less than a minute';
    var m = pyRound(minutes);
    if (m < 60) return m + ' minute' + (m === 1 ? '' : 's');
    var h = pyRound1(minutes / 60);
    return pyG(h) + ' ' + (h === 1 ? 'hour' : 'hours');
  }

  // `demostate.deadline_line`
  function deadlineLine(deadline, now, ev) {
    var none = { at: null, hours_left: null, minutes_left: null, seconds_left: null, passed: null,
      span: null, source: null, words: null };
    var source = null, words = null;
    if (ev !== null) {
      deadline = ev.deadline; words = ev.words || null; source = 'event';
    } else if (deadline) {
      source = 'demo';
    }
    if (!deadline) return Object.assign({}, none, { line: 'No deadline is set.' });
    var name = words ? words + ' (' + deadline + ')' : deadline;
    var due = epoch(deadline);
    if (due === null) {
      return Object.assign({}, none, { at: deadline, source: source, words: words,
        line: 'Deadline ' + name + ' (not a time I can read).' });
    }
    var seconds = due - nowSeconds(now);
    var minutes = seconds / 60;
    var passed = seconds < 0;
    var sp = span(Math.abs(minutes));
    var line = passed ? 'Deadline ' + name + ': passed ' + sp + ' ago.' : 'Deadline ' + name + ': ' + sp + ' left.';
    return { at: deadline, hours_left: pyRound1(minutes / 60) || 0, minutes_left: pyRound(minutes),
      seconds_left: pyRound(seconds), passed: passed, span: sp, line: line, source: source, words: words };
  }

  // ---- the Reader (demostate.Reader) ---------------------------------------------------------

  // Runs statements on ctx.rows and keeps each distinct one with how often it ran; a statement asked
  // again with the same parameters is answered from what it read the first time. Returns a function
  // (statement, params) -> rows, with `.queries()` and `.stats.reads`.
  function makeReader(rows, oneLink) {
    var ran = new Map(), seen = new Map(), nodes = new Map(), st = { reads: 0, last: null };

    function run(statement, params) {
      ran.set(statement, (ran.get(statement) || 0) + 1);
      st.reads += 1;
      st.last = rows(statement, params || {});
    }

    function links(statement, frontier) {   // Reader._links: each part's links are read once
      var known = nodes.get(statement);
      if (!known) { known = new Map(); nodes.set(statement, known); }
      var missing = frontier.filter(function (f) { return !known.has(f); });
      if (missing.length) {
        run(statement, { frontier: missing });
        missing.forEach(function (f) { known.set(f, []); });
        st.last.forEach(function (r) { known.get(r.parent).push(r); });
      }
      var byKey = new Map();
      frontier.forEach(function (f) {
        known.get(f).forEach(function (r) { byKey.set(pyDumps([r.id, r.parent]), [[r.id, r.parent], r]); });
      });
      return sortedBy(Array.from(byKey.values()), function (p) { return p[0]; }).map(function (p) { return copy(p[1]); });
    }

    function reader(statement, params) {
      var names = Object.keys(params || {});
      if (oneLink.indexOf(statement) >= 0 && names.length === 1 && names[0] === 'frontier') {
        return links(statement, params.frontier);
      }
      var key = pyDumps([statement, params || {}]);
      if (!seen.has(key)) {
        run(statement, params);
        seen.set(key, st.last);
      }
      return seen.get(key).map(copy);
    }
    reader.stats = st;
    reader.queries = function () {
      return Array.from(ran.entries()).map(function (e) { return { cypher: e[0], times: e[1] }; });
    };
    return reader;
  }

  // ---- the sorting's spread (sorting._spread, live_under) ------------------------------------

  // `sorting._spread` without `first`: spread one link at a time from the roots
  function spread(reader, step, params, roots) {
    var found = new Map(), runs = 0;
    var frontier = sortedStrings(roots);
    var seen = new Set(roots);
    while (frontier.length && runs < MAX_NEEDS_STEPS) {
      var fresh = new Map();
      reader(step, Object.assign({}, params, { frontier: frontier })).forEach(function (r) {
        if (!seen.has(r.id) && !fresh.has(r.id)) fresh.set(r.id, { title: r.title, parent: r.parent });
      });
      runs += 1;
      fresh.forEach(function (v, k) { seen.add(k); found.set(k, v); });
      frontier = sortedStrings(Array.from(fresh.keys()));
    }
    return found;
  }

  // `demostate._reach`: from the roots along a one-link query (no draft's extra links)
  function reach(reader, query, roots) {
    var found = new Map(), seen = new Set(roots), frontier = sortedStrings(Array.from(seen));
    while (frontier.length) {
      var fresh = new Map();
      reader(query, { frontier: frontier }).forEach(function (r) {
        if (!seen.has(r.id) && !fresh.has(r.id)) fresh.set(r.id, { title: r.title, parent: r.parent });
      });
      fresh.forEach(function (v, k) { seen.add(k); found.set(k, v); });
      frontier = sortedStrings(Array.from(fresh.keys()));
    }
    return found;
  }

  // ---- the graph (demostate._Graph) ----------------------------------------------------------

  // The graph facts one answer needs: the idea, its current demo, its steps, which parts are live.
  // The parts of a draft's cut are not here (a visitor has no draft), nor `top` and `parent`.
  function Graph(reader, texts, idea, pickCurrent) {
    var self = this;
    self.reader = reader;
    self.T = texts;
    self.titles = new Map();
    self.idea = self._idea(idea);
    self.versions = reader(texts.IDEA_VERSIONS, { i: self.idea.id }).map(function (r) { return r.id; });
    var demoId = pickCurrent(reader(texts.CURRENT_DEMOS, { i: self.idea.id }));
    if (demoId === null) {
      throw Object.assign(new Error('idea ' + self.idea.id + ' has no demo: no demo steps have been confirmed for it'),
        { name: 'DemoStateError' });
    }
    self.demo = reader(texts.DEMO_FACTS, { d: demoId })[0];
    self.steps = self._steps(demoId);
    self._under = new Map();
    self._prefetched = false;
    self._dropped = new Map();
    self.live = self._live();
  }

  Graph.prototype._idea = function (idea) {
    var ideas = this.reader(this.T.IDEAS);
    for (var i = 0; i < ideas.length; i++) if (ideas[i].id === idea) return ideas[i];
    throw Object.assign(new Error('there is no idea ' + idea + ' in this copy'), { name: 'DemoStateError' });
  };

  Graph.prototype._steps = function (demoId) {
    var self = this, byId = new Map();
    this.reader(this.T.DEMO_STEPS, { d: demoId }).forEach(function (r) {
      var s = byId.get(r.id);
      if (!s) { s = { id: r.id, text: r.text, parts: [] }; byId.set(r.id, s); }
      if (r.part !== null && r.part !== undefined) {
        s.parts.push({ id: r.part, title: r.part_title });
        self.titles.set(r.part, r.part_title);
      }
    });
    var order = jsonList(self.demo.ord).filter(function (i) { return byId.has(i); });
    order = order.concat(sortedStrings(Array.from(byId.keys()).filter(function (i) { return order.indexOf(i) < 0; })));
    return order.map(function (i, n) { return Object.assign({}, byId.get(i), { number: n + 1 }); });
  };

  // `_Graph._live` with no cut and no adds: {part id: title} of every part live under a current version
  Graph.prototype._live = function () {
    var self = this, live = new Map();
    this.versions.forEach(function (v) {
      var found = spread(self.reader, self.T.LIVE_STEP, { v: v }, [v]);   // sorting.live_under
      found.forEach(function (f, c) { live.set(c, f.title); });
    });
    live.forEach(function (t, c) { if (t) self.titles.set(c, t); });
    return live;
  };

  Graph.prototype.title = function (part) {
    var self = this;
    if (!self.titles.has(part)) {
      self.reader(self.T.PART_TITLES, { ids: [part] }).forEach(function (r) { self.titles.set(r.id, r.title); });
    }
    return self.titles.get(part) || part;
  };

  Graph.prototype.part = function (part) { return { id: part, title: this.title(part) }; };

  // everything under a step, exactly (`_Graph.under`)
  Graph.prototype.under = function (step) {
    var self = this;
    if (!self._under.has(step.id)) {
      if (!self._prefetched) {   // one spread from every step's parts: each part's links are read once
        self._prefetched = true;
        var every = new Map();
        self.steps.forEach(function (st) { st.parts.forEach(function (p) { every.set(p.id, p); }); });
        self._reachUnder({ id: null, parts: Array.from(every.values()) });
      }
      self._under.set(step.id, self._reachUnder(step));
    }
    return self._under.get(step.id).map(function (r) { return { id: r.id, title: r.title, how: r.how }; });
  };

  Graph.prototype._reachUnder = function (step) {
    var self = this, T = self.T;
    var parts = step.parts.map(function (p) { return p.id; });
    var rows = parts.map(function (p) { return { id: p, title: self.title(p), how: 'part', parent: null }; });
    var seen = new Set(parts);
    var frontier = sortedStrings(Array.from(seen));
    var how = new Map();
    parts.forEach(function (p) { how.set(p, 'part'); });
    while (frontier.length) {
      var fresh = new Map();
      self.reader(T.NESTED_STEP, { frontier: frontier }).forEach(function (r) {
        if (!seen.has(r.id) && !fresh.has(r.id)) {
          var h = how.get(r.parent) === 'part' || how.get(r.parent) === 'nested under a part'
            ? 'nested under a part' : 'nested under a needed part';
          fresh.set(r.id, { id: r.id, title: r.title, how: h, parent: r.parent });
        }
      });
      self.reader(T.NEEDS_OUT, { frontier: frontier }).forEach(function (r) {
        if (!seen.has(r.id) && !fresh.has(r.id)) {
          var p = how.get(r.parent);
          var h = p === 'part' || p === 'nested under a part' || p === 'needed'
            ? 'needed' : 'needed by a part nested under a needed part';
          fresh.set(r.id, { id: r.id, title: r.title, how: h, parent: r.parent });
        }
      });
      fresh.forEach(function (f, c) {
        how.set(c, f.how);
        if (f.title) self.titles.set(c, f.title);
        f.title = self.title(c);
      });
      fresh.forEach(function (f, c) { seen.add(c); });
      var ids = sortedStrings(Array.from(fresh.keys()));
      ids.forEach(function (c) { rows.push(fresh.get(c)); });
      frontier = ids;
    }
    return rows;
  };

  // why the step is broken against the live parts, or [] (`_Graph.breaks` with no draft's needs)
  Graph.prototype.breaks = function (step, live) {
    var self = this;
    self.under(step);
    var parts = step.parts.map(function (p) { return p.id; });
    var nestedParent = new Map();
    self._under.get(step.id).forEach(function (u) { if (u.how === 'nested under a part') nestedParent.set(u.id, u.parent); });

    function topOf(c) { while (parts.indexOf(c) < 0) c = nestedParent.get(c); return c; }
    function ancestorsLive(c) {
      while (nestedParent.has(c)) { c = nestedParent.get(c); if (!live.has(c)) return false; }
      return true;
    }

    var reasons = parts.filter(function (p) { return !live.has(p); })
      .map(function (p) { return { part: p, within: null, needed: null, via: [] }; });
    sortedStrings(Array.from(nestedParent.keys())).forEach(function (c) {
      if (!live.has(c) && ancestorsLive(c)) reasons.push({ part: topOf(c), within: c, needed: null, via: [] });
    });
    var roots = parts.concat(sortedStrings(Array.from(nestedParent.keys())));
    var found = reach(self.reader, self.T.NEEDS_OUT, roots);
    sortedStrings(Array.from(found.keys())).forEach(function (y) {
      if (live.has(y)) return;
      var chain = [], cur = found.get(y).parent;
      while (found.has(cur)) { chain.push(cur); cur = found.get(cur).parent; }
      if (chain.some(function (c) { return !live.has(c); }) || !live.has(cur) || !ancestorsLive(cur)) return;
      reasons.push({ part: topOf(cur), within: cur !== topOf(cur) ? cur : null, needed: y, via: chain.reverse() });
      if (found.get(y).title) self.titles.set(y, found.get(y).title);
    });
    return sortedBy(reasons, function (r) { return [r.part, r.within || '', r.needed || '']; });
  };

  // the parts a version's `goes` takes out of the idea (`_Graph.dropped_with`)
  Graph.prototype.droppedWith = function (goes) {
    var self = this, key = sortedStrings(goes);
    var k = pyDumps(key);
    if (!self._dropped.has(k)) {
      var found = spread(self.reader, self.T.NESTED_STEP, {}, key);
      var out = new Map();
      key.forEach(function (g) { out.set(g, { cut_part: g, nested: false }); });
      function depth(c) { var n = 0; while (found.has(c)) { c = found.get(c).parent; n++; } return n; }
      sortedBy(Array.from(found.keys()), function (c) { return [depth(c), c]; }).forEach(function (c) {
        if (!out.has(c)) {
          var top = found.get(c).parent;
          out.set(c, { cut_part: out.get(top).cut_part, nested: true });
        }
        if (found.get(c).title) self.titles.set(c, found.get(c).title);
      });
      self._dropped.set(k, out);
    }
    return self._dropped.get(k);
  };

  // which part was cut to take `part` out, and by which signed version (`_Graph.cut_of`, no draft)
  Graph.prototype.cutOf = function (part) {
    var self = this;
    var up = spread(self.reader, self.T.UP_STEP, {}, [part]);
    function depth(c) { var n = 0; while (up.has(c)) { c = up.get(c).parent; n++; } return n; }
    var chain = [part].concat(sortedBy(Array.from(up.keys()), function (c) { return [depth(c), c]; }));
    var rows = self.reader(self.T.DROPPED_BY, { ids: chain });
    for (var i = 0; i < chain.length; i++) {
      var c = chain[i];
      var mine = rows.filter(function (r) { return r.part === c; });
      if (mine.length) {
        var first = sortedBy(mine, function (r) { return [r.at || '', r.version]; })[0];
        return { cut_part: self.part(c), nested: c !== part,
          version: { id: first.version, signer: first.signer, at: first.at } };
      }
    }
    return { cut_part: null, nested: false, version: null };
  };

  Graph.prototype.reasonText = function (r, cutInfo) {
    var self = this;
    var culprit = r.needed || r.within || r.part;
    var out = { part: self.part(r.part), within: r.within ? self.part(r.within) : null,
      needed: r.needed ? self.part(r.needed) : null, via: r.via.map(function (v) { return self.part(v); }) };
    Object.assign(out, cutInfo);
    out.culprit = self.part(culprit);
    return out;
  };

  // ---- the change log (demostate._Log) -----------------------------------------------------

  // `records.saw`: did `record` see `other`?
  function saw(record, other) {
    if (other.copy === record.copy) return other.seq < record.seq;
    return (record.seen[other.copy] || 0) >= other.seq;
  }
  function order(rec) { return [rec.copy, rec.seq]; }   // demostate._order

  // `changes.parse_statement` / `demo.parse_statement`, as far as the reads need: a change of mind's
  // version, person, goes, adds and needs, or a demo run's run id. The log holds only statements the
  // gatekeeper has already checked in full, so the canonical-form checks are not repeated here.
  function parseChange(text) {
    var d = JSON.parse(text);
    if (d === null || typeof d !== 'object' || d.what !== 'change of mind') return null;
    return {
      version: d.version, person: d.person, goes: d.goes || [],
      adds: (d.adds || []).map(function (e) { var p = e.split('|'); return { id: p[0], parent: p[1], title: p.slice(2).join('|') }; }),
      needs: (d.needs || []).map(function (e) { var i = e.indexOf('|'); return { part: e.slice(0, i), needs: e.slice(i + 1) }; })
    };
  }
  function parseRun(text) {
    var d = JSON.parse(text);
    if (d === null || typeof d !== 'object' || d.what !== 'demo run') return null;
    return { run: d.run, step: d.step };
  }

  // What the accepted records say that the reads need, read once from the log's entries.
  function Log(entries) {
    var self = this;
    self.runs = new Map();     // run id -> the record that wrote it
    self.serves = [];          // [work, part, record]
    self.changed = [];         // [work, file, record]
    self.took = new Map();     // work -> [record order, agent] of the first TOOK
    self.versions = [];        // [record, statement]
    self.names = new Map();    // item id -> its name as the record that added it carries it
    self.tests = new Map();    // test run id -> the record that added it
    self.testLinks = new Map();   // test run id + NUL + step id -> the records of its OF links
    entries.forEach(function (e) {
      if (TAKEN.indexOf(e.kind) < 0) return;
      var rec = e.record, act = rec.action;
      switch (act.action) {
        case 'add_item': case 'add_if_absent':
          self._name(act);
          if (act.kind === 'TestRun' && act.item_id && !self.tests.has(act.item_id)) self.tests.set(act.item_id, rec);
          break;
        case 'add_link':
          if (act.link === 'OF') {
            var lk = act.from_id + '\u0000' + act.to_id;
            if (!self.testLinks.has(lk)) self.testLinks.set(lk, []);
            self.testLinks.get(lk).push(rec);
          } else if (act.link === 'SERVES') self.serves.push([act.from_id, act.to_id, rec]);
          else if (act.link === 'CHANGED') self.changed.push([act.from_id, act.to_id, rec]);
          else if (act.link === 'TOOK') {
            var a = act.from_id, b = act.to_id;
            if (!self.took.has(b) || lt([order(rec), a], self.took.get(b))) self.took.set(b, [order(rec), a]);
          }
          break;
        case 'change_of_mind':
          try { var st = parseChange(act.statement); if (st) self.versions.push([rec, st]); } catch (x) { /* not a change */ }
          break;
        case 'person_statement':
          try {
            var run = parseRun(act.statement);
            if (run && !self.runs.has(run.run)) self.runs.set(run.run, rec);
          } catch (x) { /* not a run */ }
          break;
      }
    });
  }
  // a Work's title, an Agent's name or a File's path, from the record that added the item
  Log.prototype._name = function (act) {
    var field = { Work: 'title', Agent: 'name', File: 'path' }[act.kind];
    var value = field ? (act.fields || {})[field] : null;
    if (typeof value !== 'string' || !value) return;
    var item = act.item_id;
    if (!item && act.kind === 'File') item = 'file-' + sha256Hex(value).slice(0, 16);   // actions.named_item_id
    if (item && !this.names.has(item)) this.names.set(item, value);
  };
  // `demostate._Log.link_counts`: a TestRun counts OF a step, for display, unless the log shows every record that
  // linked it came from another copy than the record that added it (a record not in the log shows nothing)
  Log.prototype.linkCounts = function (testId, stepId) {
    var add = this.tests.get(testId), links = this.testLinks.get(testId + '\u0000' + stepId);
    return !add || !links || !links.length || links.some(function (l) { return l.copy === add.copy; });
  };
  // `demostate._Log.is_own`: this copy wrote the record that added the TestRun and one that linked it OF the step
  Log.prototype.isOwn = function (testId, stepId, copyName) {
    var add = this.tests.get(testId);
    return !!add && add.copy === copyName &&
      (this.testLinks.get(testId + '\u0000' + stepId) || []).some(function (l) { return l.copy === copyName; });
  };
  Log.prototype.agentOf = function (work) { return this.took.has(work) ? this.took.get(work)[1] : null; };

  // `demostate._name_all`: {id: name}: the graph's name, else the log's, else null
  function nameAll(graph, log, query, ids, key) {
    ids = sortedStrings(uniq(ids.filter(function (i) { return i; })));
    var out = new Map();
    if (ids.length) {
      graph.reader(query, { ids: ids }).forEach(function (r) { if (r[key]) out.set(r.id, r[key]); });
    }
    var result = new Map();
    ids.forEach(function (i) { result.set(i, out.get(i) || log.names.get(i) || null); });
    return result;
  }

  // `demostate._version_changes`: the signed changes the record had not seen that drop a part under the step,
  // add a part under its parts or add a need from a part under it
  function versionChanges(graph, log, runRec, under) {
    var items = [];
    log.versions.forEach(function (vs) {
      var rec = vs[0], st = vs[1];
      if (saw(runRec, rec)) return;
      var base = { source: LOG_SOURCE, version: st.version, who: st.person, at: rec.at };
      var dropped = st.goes.length ? graph.droppedWith(st.goes) : new Map();
      sortedStrings(Array.from(dropped.keys())).forEach(function (g) {
        if (under.has(g)) {
          items.push(Object.assign({ kind: 'part dropped' }, base, { part: graph.part(g),
            cut_part: graph.part(dropped.get(g).cut_part), nested: dropped.get(g).nested }));
        }
      });
      st.adds.forEach(function (a) {
        if (under.has(a.parent)) {
          items.push(Object.assign({ kind: 'part added' }, base, { part: { id: a.id, title: a.title },
            parent: graph.part(a.parent) }));
        }
      });
      st.needs.forEach(function (n) {
        if (under.has(n.part)) {
          items.push(Object.assign({ kind: 'need added' }, base, { part: graph.part(n.part),
            needed: graph.part(n.needs) }));
        }
      });
    });
    return items;
  }

  // `demostate._changes_since`: what the run's record had not seen that sits under the step
  function changesSince(graph, log, runRec, under) {
    var T = graph.T;
    var works = new Set();
    log.serves.forEach(function (s) { if (under.has(s[1])) works.add(s[0]); });
    var items = [], firstNew = new Map();
    log.serves.forEach(function (s) {
      var w = s[0], p = s[1], rec = s[2];
      if (under.has(p) && !saw(runRec, rec)) {
        if (!firstNew.has(w) || lt(order(rec), order(firstNew.get(w)[1]))) firstNew.set(w, [p, rec]);
      }
    });
    sortedStrings(Array.from(firstNew.keys())).forEach(function (w) {
      var pr = firstNew.get(w);
      items.push({ kind: 'new work', source: LOG_SOURCE, work: w, part: graph.part(pr[0]),
        who: log.agentOf(w), recorded_through: pr[1].helper, at: pr[1].at });
    });
    log.changed.forEach(function (c) {
      if (works.has(c[0]) && !saw(runRec, c[2])) {
        items.push({ kind: 'new file', source: LOG_SOURCE, work: c[0], file_id: c[1],
          who: log.agentOf(c[0]), recorded_through: c[2].helper, at: c[2].at });
      }
    });
    var wanted = items.filter(function (i) { return i.kind === 'new work' || i.kind === 'new file'; });
    var titlesOf = nameAll(graph, log, T.WORK_TITLES, wanted.map(function (i) { return i.work; }), 'title');
    var agentsOf = nameAll(graph, log, T.AGENT_NAMES, wanted.map(function (i) { return i.who; }), 'name');
    wanted.forEach(function (i) {   // a name neither the graph nor the log has is null, never the id
      i.work_title = titlesOf.has(i.work) ? titlesOf.get(i.work) : null;
      i.agent_name = i.who ? (agentsOf.has(i.who) ? agentsOf.get(i.who) : null) : null;
    });
    items = items.concat(versionChanges(graph, log, runRec, under));
    return { items: sortedBy(items, function (i) { return [i.at, i.kind, pyDumps(i)]; }), works: works };
  }

  // `demostate._hhmm`
  function hhmm(at) {
    return typeof at === 'string' && at.length >= 16 && epoch(at) !== null ? at.slice(11, 16) : 'an unknown time';
  }
  // `demostate.test_line`: one plain sentence for a test result
  function testLine(t) {
    var where = !t.commit ? 'outside git' : 'on commit ' + t.short + (t.dirty ? ' with uncommitted changes' : '');
    var who = t.laptop ? 'on ' + t.laptop + '\'s laptop' : 'on a laptop this copy cannot name';
    var at = hhmm(t.at);
    if (t.result === 'timed out') {
      var after = t.seconds !== '' && t.seconds !== null && t.seconds !== undefined ? ' after ' + t.seconds + ' seconds' : '';
      return 'Test timed out at ' + at + after + ' ' + where + ' ' + who + '.';
    }
    var code = t.result === 'failed' && t.exit_code !== '' && t.exit_code !== null && t.exit_code !== undefined
      ? ' (exit ' + t.exit_code + ')' : '';
    return 'Test ' + t.result + ' at ' + at + ' ' + where + ' ' + who + code + '.';
  }

  // `demostate._test_fields`: a TestRun row read defensively; null when it is not a result
  function testFields(r) {
    function text(v) { return typeof v === 'string' ? v : null; }
    var result = text(r.result), at = text(r.at);
    if (demoTestResults().indexOf(result) < 0 || at === null || typeof r.id !== 'string') return null;
    var commit = text(r.commit), code = text(r.exit_code), secs = text(r.seconds);
    var output = text(r.output) || '';
    return { result: result, at: at, commit: commit !== null && TEST_COMMIT.test(commit) ? commit : '',
      dirty: r.dirty === 'yes', seconds: secs !== null && TEST_SECONDS.test(secs) ? secs : '',
      exit_code: code !== null && TEST_EXIT.test(code) ? code : '',
      output: output.replace(TEST_ANSI, '').replace(TEST_CONTROL, '') };
  }
  function demoTestResults() { return ['passed', 'failed', 'timed out']; }

  // `demostate._Tests` with no project folder: each step's TestRun rows, read once, shaped and compared
  function TestReads(graph, log) {
    this.log = log;
    this.graph = graph;
    this.rows = new Map();
    var self = this;
    var ids = graph.steps.map(function (s) { return s.id; });
    (ids.length ? graph.reader(graph.T.TEST_RUNS, { steps: ids }) : []).forEach(function (r) {
      var f = testFields(r);
      if (f === null || !log.linkCounts(r.id, r.step)) return;
      if (!self.rows.has(r.step)) self.rows.set(r.step, []);
      self.rows.get(r.step).push(Object.assign({ id: r.id, step: r.step }, f));
    });
  }
  TestReads.prototype.newest = function (stepId) {
    var mine = this.rows.get(stepId) || [];
    if (!mine.length) return null;
    var r = mine.reduce(function (a, b) { return lt([a.at, a.id], [b.at, b.id]) ? b : a; });
    var rec = this.log.tests.get(r.id) || null;
    var t = { id: r.id, result: r.result, at: r.at, laptop: rec ? rec.copy : null, commit: r.commit,
      short: r.commit.slice(0, 7), dirty: r.dirty, seconds: r.seconds, exit_code: r.exit_code, output: r.output };
    t.line = testLine(t);
    return t;
  };
  // the reasons to test again since the result's own record (never "work landed": a visitor has no project folder)
  TestReads.prototype.again = function (t, under) {
    var rec = this.log.tests.get(t.id) || null;
    if (rec === null) {
      return [{ kind: 'no record', source: LOG_SOURCE, at: t.at,
        what: 'the result\'s own record is not in this copy\'s change log, so what changed since cannot be told' }];
    }
    var items = versionChanges(this.graph, this.log, rec, under).filter(function (i) {
      return TEST_AGAIN_KINDS.indexOf(i.kind) >= 0;
    });
    return sortedBy(items, function (i) { return [i.at, i.kind, pyDumps(i)]; });
  };

  // `demostate._tests_part`
  function testsPart(steps) {
    var seen = steps.filter(function (s) { return s.test !== null; }).map(function (s) { return s.test; });
    function n(r) { return seen.filter(function (t) { return t.result === r; }).length; }
    return { on: true,
      line: seen.length + ' of ' + steps.length + ' steps have a test result: ' + n('passed') + ' passed, ' +
        n('failed') + ' failed, ' + n('timed out') + ' timed out.',
      to_test_again: steps.filter(function (s) { return s.test_again && s.test_again.length; }).length,
      cannot_see: TESTS_CANNOT_SEE.slice() };
  }

  // `demostate._state` with no project folder: each step of the current demo with its state
  function demoSteps(graph, log, now, tests) {
    var T = graph.T, reader = graph.reader;
    var stepIds = graph.steps.map(function (s) { return s.id; });
    var newest = new Map();
    (stepIds.length ? reader(T.RUNS, { steps: stepIds }) : []).forEach(function (r) {
      var n = newest.get(r.step);
      if (!n || lt([n.at || '', n.id], [r.at || '', r.id])) newest.set(r.step, r);
    });
    var testReads = tests ? new TestReads(graph, log) : null;
    var out = [];
    graph.steps.forEach(function (step) {
      var under = graph.under(step);
      var ids = new Set(under.map(function (u) { return u.id; }));
      var broken = graph.breaks(step, graph.live);
      var run = newest.get(step.id) || null;
      var state;
      if (broken.length) {
        state = BROKEN;
        broken.map(function (r) { return graph.reasonText(r, graph.cutOf(r.needed || r.within || r.part)); });
      } else if (run === null) {
        state = NEVER_RUN;
      } else {
        var runRec = log.runs.get(run.id) || null;
        var items;
        if (runRec === null) {
          items = [1];   // "no record": the run's own record is not in the log, so what changed cannot be told
        } else {
          items = changesSince(graph, log, runRec, ids).items;
          nameAll(graph, log, T.FILE_PATHS, items.filter(function (i) { return i.kind === 'new file'; })
            .map(function (i) { return i.file_id; }), 'path');
        }
        state = items.length ? RUN_AGAIN : WORKED;
      }
      var row = { number: step.number, id: step.id, text: step.text };
      if (tests) {
        var t = testReads.newest(step.id);
        row.test = t;
        row.test_again = t ? testReads.again(t, ids) : null;
        if (state !== BROKEN && t && t.result !== 'passed') state = TEST_FAILED;
      }
      row.state = state;
      row.rank = state === BROKEN || state === TEST_FAILED ? 0 : 1;
      out.push(row);
    });
    return out;
  }

  // ---- the event's own reads (eventstate.py) ------------------------------------------------

  // `demo.pick_current`: the id whose (at, id) is largest, or null
  function pickCurrent(rows) {
    if (!rows.length) return null;
    return sortedBy(rows, function (r) { return [r.at || '', r.id]; }).pop().id;
  }

  // `eventstate.resolve_idea`
  function resolveIdea(reader, texts, idea) {
    var ideas = reader(texts.IDEAS).map(function (r) { return r.id; });
    if (idea !== null && idea !== undefined) {
      if (ideas.indexOf(idea) < 0) throw EventStateError('there is no idea ' + idea + ' in this copy', 404);
      return idea;
    }
    if (ideas.length > 1) {
      throw EventStateError('this copy has more than one idea (' + ideas.join(', ') + '): give idea=ID', 422);
    }
    return ideas.length ? ideas[0] : null;
  }

  // `eventstate._ordered`: rows in the order the event lists them, any it does not list after
  function ordered(rows, orderText) {
    var byId = new Map();
    rows.forEach(function (r) { byId.set(r.id, r); });
    var ids = jsonList(orderText).filter(function (i) { return byId.has(i); });
    var rest = sortedStrings(Array.from(byId.keys()).filter(function (i) { return ids.indexOf(i) < 0; }));
    return ids.concat(rest).map(function (i) { return byId.get(i); });
  }

  // `eventstate._sources`
  function sourcesOf(text) {
    return jsonList(text).map(function (e) {
      var s = String(e), parts = [];
      for (var n = 0; n < 3; n++) {   // str.split("|", 3): at most four parts, the last keeps the rest
        var i = s.indexOf('|');
        if (i < 0) break;
        parts.push(s.slice(0, i));
        s = s.slice(i + 1);
      }
      parts.push(s);
      while (parts.length < 4) parts.push('');
      return { key: parts[0], address: parts[3], read: parts[1], sha256: parts[2] };
    });
  }

  // `eventstate.read_event`
  function readEvent(reader, Q, eventId) {
    var facts = reader(Q.EVENT_FACTS, { e: eventId })[0];
    var sources = sourcesOf(facts.sources);
    var byKey = new Map();
    sources.forEach(function (s) { byKey.set(s.key, s); });
    function sourceOf(row) {
      var s = byKey.get(row.source) || {};
      return { source: row.source, source_address: 'address' in s ? s.address : null,
        source_read: 'read' in s ? s.read : null };
    }
    var lines = ordered(reader(Q.EVENT_LINES, { e: eventId }), facts.line_order).map(function (r) {
      return Object.assign({ id: r.id, name: r.name, points: points(r.points), words: r.words }, sourceOf(r));
    });
    var items = ordered(reader(Q.EVENT_ITEMS, { e: eventId }), facts.item_order).map(function (r) {
      return Object.assign({ id: r.id, words: r.words }, sourceOf(r));
    });
    return { id: facts.id, name: facts.name, deadline: facts.deadline || null,
      deadline_words: facts.deadline_words || null, at: facts.at, signed_by: facts.signer,
      sources: sources, lines: lines, items: items };
  }

  // `eventstate._why`: why a marked part does not count, in one plain line
  function why(part, cuts) {
    if (!cuts.length) return 'it is not in any current version of the idea';
    var c = sortedBy(cuts, function (r) { return [r.distance, r.at || '', r.version]; })[0];
    var when = c.at ? ' at ' + c.at : '';
    var cut = c.signer ? personName(c.signer) + ' cut' : null;   // hooks.person_name
    if (c.cut_part === part) return cut ? cut + ' it' + when : 'it was cut' + when;
    var title = c.cut_title || c.cut_part;
    return cut ? cut + ' ' + title + when + ', the part it is nested under'
      : title + ' was cut' + when + ', the part it is nested under';
  }

  // `hooks.person_name`: a name stored all in lower case starts with a capital
  function personName(name) {
    var n = String(name == null || name === '' ? 'someone' : name).replace(/[\x00-\x1f\x7f\s]+/g, ' ').trim();
    if (n.length > 60) n = n.slice(0, 59).replace(/\s+$/, '') + '\u2026';
    return n === n.toLowerCase() && n !== n.toUpperCase() && n ? n.charAt(0).toUpperCase() + n.slice(1) : n;
  }

  function push(map, key, value) {
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(value);
  }

  // `eventstate.event_state` for a copy with no project folder, `now` = ctx.now
  function eventState(rows, entries, now, queries, idea, tests) {
    var Q = queries.eventstate, S = queries.sorting;
    if (!Q || !S) throw new Error('the queries file has no `eventstate` or `sorting` part');
    ['EVENT_FACTS', 'EVENT_LINES', 'EVENT_ITEMS', 'ANSWERS_FACTS', 'LINE_WALK', 'ITEM_WALK', 'LIVE_PARTS', 'CUT_OF']
      .forEach(function (k) { if (typeof Q[k] !== 'string') throw new Error('the queries file has no eventstate.' + k); });
    ['LIVE_STEP', 'DROPPED_STEP'].forEach(function (k) {
      if (typeof S[k] !== 'string') throw new Error('the queries file has no sorting.' + k);
    });
    var texts = Object.assign({}, T, { LIVE_STEP: S.LIVE_STEP, NESTED_STEP: S.DROPPED_STEP });
    var reader = makeReader(rows, [texts.NESTED_STEP, texts.NEEDS_OUT, texts.UP_STEP]);

    var ideaId = resolveIdea(reader, texts, idea);
    var current = pickCurrent(reader(texts.CURRENT_EVENTS));
    var ev = current ? readEvent(reader, Q, current) : null;
    var answersId = ideaId ? pickCurrent(reader(texts.CURRENT_ANSWERS, { i: ideaId })) : null;
    var demoId = ideaId ? pickCurrent(reader(texts.CURRENT_DEMOS, { i: ideaId })) : null;
    var demoDeadline = demoId ? reader(texts.DEMO_FACTS, { d: demoId })[0].deadline : null;
    // demostate.event_deadline
    var evDeadline = null;
    var cur2 = pickCurrent(reader(texts.CURRENT_EVENTS));
    if (cur2 !== null) {
      var drow = reader(texts.EVENT_DEADLINE, { e: cur2 })[0];
      evDeadline = { id: drow.id, name: drow.name, deadline: drow.deadline || '', words: drow.words || '' };
    }
    var clock = deadlineLine(demoDeadline, now, evDeadline);

    var parts = [], steps = [], states = new Map(), testsAnswer = null;
    if (ideaId) {
      parts = reader(Q.LIVE_PARTS, { i: ideaId }).map(function (r) { return { id: r.id, title: r.title }; });
    }
    if (demoId) {
      var graph = new Graph(reader, texts, ideaId, pickCurrent);
      var stepRows = demoSteps(graph, new Log(entries), now, tests);
      var byNumber = sortedBy(stepRows, function (s) { return s.number; });
      steps = byNumber.map(function (s) {
        return tests ? { id: s.id, title: s.text, state: s.state, test: s.test, test_again: s.test_again }
          : { id: s.id, title: s.text };
      });
      if (tests) testsAnswer = testsPart(stepRows);
      stepRows.forEach(function (s) { states.set(s.id, s.state); });
    }

    var answers = null;
    var answered = new Map(), notCounting = new Map(), shown = new Map(), older = new Map();
    if (answersId) {
      var a = reader(Q.ANSWERS_FACTS, { a: answersId })[0];
      var marks = [];
      var lineRows = reader(Q.LINE_WALK, { a: answersId, i: ideaId });
      var gone = lineRows.filter(function (r) { return !(r.live_under && r.live_under.length); })
        .map(function (r) { return r.part; });
      var cuts = gone.length ? reader(Q.CUT_OF, { ids: sortedStrings(uniq(gone)), i: ideaId }) : [];
      lineRows.forEach(function (r) {
        marks.push([r.part, r.line]);
        if (r.live_under && r.live_under.length) {
          push(answered, r.line, { id: r.part, title: r.title });
        } else {
          var mine = cuts.filter(function (c) { return c.part === r.part; });
          push(notCounting, r.line, { id: r.part, title: r.title, why: why(r.part, mine) });
        }
      });
      reader(Q.ITEM_WALK, { a: answersId, d: demoId || '' }).forEach(function (r) {
        marks.push([r.step, r.item]);
        if (r.current) {
          push(shown, r.item, { id: r.step, title: r.title, state: states.has(r.step) ? states.get(r.step) : null });
        } else {
          push(older, r.item, { id: r.step, title: r.title, why: 'it is a step of an older demo, not the current one' });
        }
      });
      answers = { id: a.id, at: a.at, signed_by: a.signer, event: a.event, marks: sortedBy(marks, function (m) { return m; }) };
    }

    var lines = ev ? ev.lines.map(function (ln) {
      return Object.assign({}, ln, { answered_by: answered.get(ln.id) || [], not_counting: notCounting.get(ln.id) || [] });
    }) : [];
    var items = ev ? ev.items.map(function (it) {
      return Object.assign({}, it, { shown_by: shown.get(it.id) || [], not_counting: older.get(it.id) || [] });
    }) : [];
    if (ev) {
      ev = { id: ev.id, name: ev.name, deadline: ev.deadline, deadline_words: ev.deadline_words, at: ev.at,
        signed_by: ev.signed_by, sources: ev.sources };
    }

    // eventstate._WHAT: what each read says it is for
    var what = new Map();
    Object.keys(WALK_WHAT).forEach(function (k) { what.set(Q[k], WALK_WHAT[k]); });
    READ_NAMES.forEach(function (k) { what.set(texts[k], k.toLowerCase().replace(/_/g, ' ')); });
    what.set(texts.CURRENT_EVENTS, 'the events no event replaces');
    what.set(texts.CURRENT_ANSWERS, "the idea's answers lists no list replaces");

    var result = { idea: ideaId, event: ev, clock: clock, lines: lines, items: items, answers: answers, parts: parts,
      steps: steps,
      queries: reader.queries().map(function (q) {
        return { what: what.has(q.cypher) ? what.get(q.cypher) : 'query', cypher: q.cypher, times: q.times };
      }),
      reads: reader.stats.reads, cannot_see: CANNOT_SEE.slice(),
      other_sources: OTHER_SOURCES.concat(demoId ? ['the change log (changes.jsonl), read for each step\'s state'] : []) };
    if (tests) result.tests = testsAnswer;   // null when the copy has no demo
    return result;
  }

  // `researchstate.read_line_kinds`: {line id: tag} from the current Event's LineKinds item through TAGS;
  // empty when the copy's kinds have no tags or the event has none. A separate reader, as in `PageData.event`
  // (its read is not among the answer's queries).
  var TAGS = ['checkable', 'judgment', 'mixed'];
  function readLineKinds(ctx, eventId) {
    var kinds = ctx.kinds, links = kinds.links && kinds.links.TAGS;
    var ok = kinds.fields && Object.prototype.hasOwnProperty.call(kinds.fields, 'LineKinds') && links &&
      links.some(function (p) { return p[0] === 'LineKinds' && p[1] === 'Event'; });
    if (eventId === null || eventId === undefined || !ok) return {};
    var found = ctx.rows(T.LINE_TAGS, { e: eventId });
    for (var i = 0; i < found.length; i++) {
      var pairs;
      try { pairs = typeof found[i].text === 'string' ? JSON.parse(found[i].text) : []; } catch (e) { continue; }
      var out = {};
      if (!Array.isArray(pairs)) return out;
      pairs.forEach(function (p) {
        if (Array.isArray(p) && p.length === 2 && TAGS.indexOf(p[1]) >= 0) out[p[0]] = p[1];
      });
      return out;
    }
    return {};
  }

  // `PageData.event(idea, person=None, project=None)`: what GET /api/event gives a visitor. Throws an
  // error with a numeric `status` (404 for an idea that is not here, 422 for several ideas and none
  // asked for), as `EventStateError` does.
  function event(ctx, idea) {
    var state;
    // the switch `demo_tests`: the page answers no `/api/switches`, so a context with no `switches` has every
    // switch off (as the app reads it); only a context that carries `switches.demo_tests === true` shows results
    var tests = !!(ctx.switches && ctx.switches.demo_tests === true);
    try {
      state = eventState(ctx.rows, ctx.entries, ctx.now, ctx.queries, idea, tests);
    } catch (e) {
      if (e && e.name === 'DemoStateError') throw EventStateError(e.message);   // `PageData.event`: a plain 422
      throw e;
    }
    if (state.event) {   // `saved`: a visitor holds no pasted page (`sources/` is never in the replay)
      state.event.sources.forEach(function (s) { s.saved = false; });
    }
    var out = { ok: true, idea: state.idea, person: null };
    Object.keys(state).forEach(function (k) { if (k !== 'idea') out[k] = state[k]; });
    var tags = state.event ? readLineKinds(ctx, state.event.id) : {};
    if (Object.keys(tags).length) out.line_kinds = tags;
    return out;
  }
  event.EventStateError = EventStateError;
  event.texts = T;   // the copied Cypher texts, for the parity test
  event.deadlineLine = deadlineLine;   // for the parity test
  event.sha256Hex = sha256Hex;

  RelateAnswers.event = event;
  if (typeof module !== 'undefined' && module.exports) module.exports = RelateAnswers;
})(typeof window !== 'undefined' ? window : globalThis);
