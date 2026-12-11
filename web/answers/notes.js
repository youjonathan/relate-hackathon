/* The Notes answer of the judges' no-install page: RelateAnswers.notes(ctx) gives what `GET /api/notes` gives
   for a visitor, from the replayed database. A classic script: it sets window.RelateAnswers.notes (module.exports
   when node loads it). A port of `notesrecords.read_edits` and `noteswrites.compose` and the shape of
   `NotesWriter.get`. ctx is {rows, kinds, ...} (web/replay.js). A visitor has no person, no seen mark, no key and
   no helper, so: off false, no_kinds false, reason "", source null, writing false, error "", seen null, pending [].
   The base is the state before the newest edit (compose's no-seen-mark case). */
(function (root) {
  'use strict';

  var RelateAnswers = root.RelateAnswers = root.RelateAnswers || {};

  // `notesrecords` (KIND, FIELDS, WROTE, FROM_LINK, SECTIONS) and `noteswrites.LOG_MAX`
  var KIND = 'NotesEdit';
  var FIELDS = ['at', 'by', 'who', 'undecided', 'said', 'from', 'seq'];
  var WROTE = 'WROTE_NOTES';
  var FROM_LINK = 'NOTES_FROM';
  var SECTIONS = ['who', 'undecided'];
  var LOG_MAX = 20;

  // The Cypher text is not in queries.json (it is private in `notesrecords`); it is copied word for word from
  // `notesrecords._EDITS`, and the parity test (tests/test_web_notes.py) holds it equal.
  var EDITS = 'MATCH (e:NotesEdit) OPTIONAL MATCH (e)-[:NOTES_FROM]->(t:TalkTurn) ' +
    'RETURN e.id AS id, e.at AS at, e.by AS by, e.who AS who, e.undecided AS undecided, e.said AS said, ' +
    'e.from AS from, e.seq AS seq, t.id AS turn ORDER BY e.seq, e.at, e.id, t.id';

  function str(v) { return typeof v === 'string' ? v : ''; }

  // `notesrecords.parse_lines`
  function parseLines(text) {
    var value;
    try { value = typeof text === 'string' ? JSON.parse(text) : null; } catch (e) { return []; }
    return Array.isArray(value) ? value.filter(function (v) { return typeof v === 'string'; }) : [];
  }

  // `notesrecords._kinds_allow`
  function kindsAllow(kinds) {
    if (!kinds || !kinds.fields || !kinds.links) return false;
    var have = kinds.fields[KIND];
    if (!Array.isArray(have) || !FIELDS.every(function (f) { return have.indexOf(f) >= 0; })) return false;
    function pairs(link, a, b) {
      return (kinds.links[link] || []).some(function (p) { return p[0] === a && p[1] === b; });
    }
    return pairs(WROTE, 'Agent', KIND) && pairs(FROM_LINK, KIND, 'TalkTurn');
  }

  function less(a, b) { return a < b ? -1 : (a > b ? 1 : 0); }

  // `notesrecords._seq`: a whole number from 0 up, anything else counts as 0
  function seqOf(v) { return typeof v === 'number' && isFinite(v) && Math.floor(v) === v && v >= 0 ? v : 0; }

  // `notesrecords.read_edits`: oldest first, by `seq`, then `at`, then id (`notesrecords.order_key`)
  function readEdits(ctx) {
    if (!kindsAllow(ctx.kinds)) return [];
    var out = {};
    ctx.rows(EDITS, {}).forEach(function (r) {
      var id = str(r.id);
      var e = out[id];
      if (!e) {
        out[id] = e = { id: id, at: str(r.at), by: str(r.by), who: parseLines(r.who), undecided: parseLines(r.undecided),
                        said: str(r.said), 'from': str(r['from']), seq: seqOf(r.seq), turn: '' };
      }
      if (str(r.turn) > e.turn) e.turn = str(r.turn);
    });
    return Object.keys(out).map(function (k) { return out[k]; })
      .sort(function (a, b) { return less(a.seq, b.seq) || less(a.at, b.at) || less(a.id, b.id); });
  }

  // `noteswrites.compose` with no seen mark
  function compose(edits) {
    var empty = { who: [], undecided: [] };
    var states = edits.map(function (e) { return { who: e.who, undecided: e.undecided }; });
    var current = states.length ? states[states.length - 1] : empty;
    var base = states.length >= 2 ? states[states.length - 2] : empty;
    var numbers = {};
    var count = 0;
    var sections = {}, removed = {};
    SECTIONS.forEach(function (name) {
      var lines = [];
      current[name].forEach(function (line) {
        var i = edits.length - 1;
        while (i > 0 && states[i - 1][name].indexOf(line) >= 0) i -= 1;
        if (!(edits[i].id in numbers)) numbers[edits[i].id] = ++count;
        lines.push({ text: line, src: numbers[edits[i].id], added: base[name].indexOf(line) < 0 });
      });
      sections[name] = lines;
      removed[name] = base[name].filter(function (line) { return current[name].indexOf(line) < 0; });
    });
    var byId = {};
    edits.forEach(function (e) { byId[e.id] = e; });
    var sources = Object.keys(numbers).map(function (eid) {
      var e = byId[eid];
      return { n: numbers[eid], edit: eid, at: e.at, by: e.by, 'from': e['from'], turn: e.turn };
    });
    var log = edits.slice(-LOG_MAX).map(function (e) {
      return { edit: e.id, at: e.at, by: e.by, 'from': e['from'], said: e.said };
    });
    return { sections: sections, removed: removed, sources: sources, log: log,
             newest: edits.length ? edits[edits.length - 1].id : '' };
  }

  // `GET /api/notes` for a visitor
  function notes(ctx) {
    var view = compose(readEdits(ctx));
    return { off: false, no_kinds: false, reason: '', source: null, writing: false, error: '',
             sections: view.sections, removed: view.removed, sources: view.sources, log: view.log, newest: view.newest,
             seen: null, pending: [] };
  }
  notes.texts = { EDITS: EDITS };   // the copied Cypher text, for the parity test

  RelateAnswers.notes = notes;
  if (typeof module !== 'undefined' && module.exports) module.exports = RelateAnswers;
})(typeof window !== 'undefined' ? window : globalThis);
