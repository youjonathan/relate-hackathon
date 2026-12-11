/* The app's answers for the judges' page, in the browser: a port of the read side of src/gatekeeper/pagedata.py
   (docs/page-data.md). Each answer takes the replay's context `ctx` ({rows, entries, now, copy, kinds, queries}
   from web/replay.js) and gives the JSON the page server gives for the same route on a copy at the same
   point: copies (/api/copies), changes (/api/changes), change (/api/changes/<id>), helpers (/api/helpers) and
   graph (/api/graph?version=). An unknown id throws RelateAnswers.NotFound (status 404). A classic script: it
   sets RelateAnswers.copies, .changes, .change, .helpers, .graph and .NotFound (and module.exports when node
   loads it); labels.js and sorting.js come first. */
(function (root) {
  'use strict';

  var A = root.RelateAnswers = root.RelateAnswers || {};

  function part(name) {
    if (A[name]) return A[name];
    if (typeof require !== 'undefined') return require('./' + name.toLowerCase() + '.js');
    throw new Error('web/answers/' + name.toLowerCase() + '.js must load before pagedata.js');
  }
  function Labels() { return part('Labels'); }
  function Sorting() { return part('Sorting'); }

  var NAME_FIELDS = ['title', 'sentence', 'name', 'path'];
  // what the page never draws: a helper's own words are shown to people only, as items of the copy
  var NOT_DRAWN_KINDS = ['SaidBack'];
  var NOT_DRAWN_LINKS = ['SAID'];
  // the room readings are not drawn either (pagedata.ROOM_KINDS, ROOM_LINKS)
  var ROOM_KINDS = ['Room', 'Taking', 'RunChange'];
  var ROOM_LINKS = ['READ_ROOM', 'TAKES', 'CHANGES_RUN'];
  // nor are the pins, the product drawings or the design rounds (pagedata.PIN_KINDS, PIN_LINKS)
  var PIN_KINDS = ['Picture', 'Pin', 'PinReply', 'PinState', 'ProductDrawing', 'DesignRound', 'DesignVersion', 'DesignAdvice', 'DesignPick'];
  var PIN_LINKS = ['PINNED_ON', 'REPLIED', 'DRAWS', 'DRAWN_ON', 'ROUND_ON', 'ROUND_FOR', 'ROUND_AFTER', 'VERSION_OF', 'SHOWN_AS', 'MADE_VERSION', 'ADVICE_OF', 'ADVISED', 'PICK_IN'];
  // the open questions are not drawn either (pagedata.QUESTION_KINDS, QUESTION_LINKS)
  var QUESTION_KINDS = ['Question', 'Option', 'Pick', 'Raised'];
  var QUESTION_LINKS = ['ASKS', 'ASKED_UNDER', 'OPTION_OF', 'OFFERS_OPTION', 'PICKS', 'PICK_OF', 'PICKED', 'BECAME', 'RESTED_ON', 'RAISES', 'RAISED_ON', 'ASKED_FROM'];
  var SAID_MAX = 200; // saidback.SAID_MAX

  // pagedata.NotFound: the id asked about is not in the copy's graph
  var NotFound = A.NotFound || (function () {
    function NotFound(message) {
      var e = new Error(message);
      e.name = 'NotFound';
      e.status = 404;
      e.isNotFound = true;
      return e;
    }
    return NotFound;
  })();
  A.NotFound = NotFound;

  var NON_HELPER_TOOLS = ['crew', 'talk box'];   // sorting.NON_HELPER_TOOLS: research.CREW_TOOL and the talk box's tool
  function has(obj, key) { return Object.prototype.hasOwnProperty.call(obj, key); }

  // ---- saidback.py ----

  // the characters saidback._ODD turns into spaces, and the white space str.split() collapses, by code point
  function charClass(ranges) {
    return new RegExp('[' + ranges.map(function (r) {
      return r.map(function (c) { return String.fromCharCode(92) + 'u' + ('0000' + c.toString(16)).slice(-4); }).join('-');
    }).join('') + ']', 'g');
  }
  var ODD = charClass([[0x00, 0x1f], [0x7f, 0x9f], [0x2028], [0x2029], [0x202a, 0x202e], [0x2066, 0x2069], [0x200e], [0x200f], [0x61c]]);
  var PY_WHITE = charClass([[0x09, 0x0d], [0x1c, 0x1f], [0x20], [0x85], [0xa0], [0x1680], [0x2000, 0x200a], [0x2028], [0x2029], [0x202f], [0x205f], [0x3000]]);
  var PY_SPACE_END = new RegExp(PY_WHITE.source + '+$');

  // saidback.clean: the line on one line; anything that is not text is empty
  function saidClean(text) {
    if (typeof text !== 'string') text = (text === null || text === undefined) ? '' : String(text);
    return text.replace(ODD, ' ').split(PY_WHITE).filter(function (x) { return x !== ''; }).join(' ');
  }

  // saidback.shown: the cleaned line, more than SAID_MAX characters cut to SAID_MAX ending in an ellipsis; null
  // when nothing is left
  function shown(text) {
    text = saidClean(text);
    var cps = Array.from(text);
    if (cps.length > SAID_MAX) text = cps.slice(0, SAID_MAX - 1).join('').replace(PY_SPACE_END, '') + '…';
    return text || null;
  }

  // pagedata.clean_said: a helper's line as the page shows it; None for anything that is not text
  function cleanSaid(line) {
    if (typeof line !== 'string') return null;
    return shown(line);
  }

  // ---- small helpers of pagedata.py ----

  // pagedata._newest
  function newest(a, b) {
    var best = null;
    [a, b].forEach(function (x) { if (x && (best === null || x > best)) best = x; });
    return best;
  }

  // pagedata._plural
  function plural(n, word) {
    if (n === 1) return n + ' ' + word;
    return n + ' ' + (word.slice(-1) === 'y' ? word.slice(0, -1) + 'ies' : word + 's');
  }

  // pagedata._display
  function display(props, id) {
    for (var i = 0; i < NAME_FIELDS.length; i++) {
      var v = props[NAME_FIELDS[i]];
      if (v !== undefined && v !== null && v !== '' && v !== 0 && v !== false) return Sorting().short(String(v));
    }
    return Sorting().short(id);
  }

  // pagedata._saved_list: what a Version keeps in `part_notes` or `drop_reasons`: a JSON list of lists of text;
  // an empty list when the field is absent or is not that
  function savedList(text, width) {
    if (typeof text !== 'string') return [];
    var got;
    try { got = JSON.parse(text); } catch (e) { return []; }
    if (!Array.isArray(got) || !got.every(function (e) {
      return Array.isArray(e) && e.length === width && e.every(function (x) { return typeof x === 'string'; });
    })) return [];
    return got;
  }

  // pagedata._why_text
  function whyText(why) {
    var short = Sorting().short, parts = [];
    why.forEach(function (w) {
      if (w.way === 'dropped choice') {
        parts.push('its work serves "' + short(w.choice_title) + '", which is no longer live');
      } else if (w.way === 'shared file') {
        var names = w.dropped.slice(0, 3).map(function (d) { return '"' + short(d.title) + '"'; }).join(', ');
        parts.push('its work changed ' + short(w.file) + ', which work for ' + names + ' also changed');
      } else {
        parts.push('"' + short(w.choice_title) + '" needs "' + short(w.needed_title) + '", which is no longer live');
      }
    });
    return Array.from(new Set(parts)).join('; ');
  }

  // PageData._rows: one named Cypher text of web/queries.json (the module-level constants of pagedata.py)
  function rows(ctx, name, params) { return ctx.rows(ctx.queries.pagedata[name], params || {}); }

  // PageData.__init__ and session.play: the page server's copy for a played session is named "<copy>-replay"
  // and says it is a replay of <copy> (its folder holds the session marker)
  function copyNames(ctx) {
    var suffix = '-replay';
    if (ctx.copy.length > suffix.length && ctx.copy.slice(-suffix.length) === suffix) {
      return { name: ctx.copy, replayOf: ctx.copy.slice(0, -suffix.length) };
    }
    return { name: ctx.copy + suffix, replayOf: ctx.copy };
  }

  // ---- the copies and their sync status ----

  // PageData.copies
  function copies(ctx) {
    var entries = ctx.entries;
    var own = entries.filter(function (e) { return e.kind === 'own'; });
    var ownAt = null;
    own.forEach(function (e) { ownAt = newest(ownAt, e.record.at); });
    var others = new Map();
    entries.forEach(function (e) {
      if (e.kind === 'own') return;
      var rec = e.record, name = rec.copy;
      if (typeof name !== 'string') return;
      if (!others.has(name)) {
        others.set(name, { copy: name, highest_seq: 0, records: 0, newest_record_at: null, last_received_at: null });
      }
      var o = others.get(name);
      o.records += 1;
      if (Number.isInteger(rec.seq)) o.highest_seq = Math.max(o.highest_seq, rec.seq);
      o.newest_record_at = newest(o.newest_record_at, rec.at);
      o.last_received_at = newest(o.last_received_at, e.at);
    });
    var names = copyNames(ctx);
    others.delete(names.name);   // the viewer is never one of the other laptops
    var listed = Sorting().sortedIds(others.keys()).map(function (k) { return others.get(k); });
    return {
      copy: names.name, replay_of: names.replayOf, kinds: ctx.kinds.name, served_at: ctx.now,
      own_records: own.length, own_newest_at: ownAt,
      others: listed,
      coverage: 'all ' + plural(entries.length, 'log entry') + ' in changes.jsonl: ' + plural(own.length, 'own record') +
        ', records read from ' + plural(listed.length, 'other copy')
    };
  }

  // ---- changes of mind ----

  // PageData._product_fields: for each version row, `product`, `part_notes` and `drop_reasons`
  function productFields(ctx, rs) {
    var decoded = new Map(), ids = new Set();
    rs.forEach(function (r) {
      var notes = savedList(r.part_notes, 2), drops = savedList(r.drop_reasons, 3);
      decoded.set(r.id, [notes, drops]);
      notes.concat(drops).forEach(function (e) { ids.add(e[0]); });
    });
    var names = new Map();
    if (ids.size) rows(ctx, 'PART_NAMES', { ids: Sorting().sortedIds(ids) }).forEach(function (c) { names.set(c.id, c.title); });
    var out = new Map();
    rs.forEach(function (r) {
      var d = decoded.get(r.id), notes = d[0], drops = d[1];
      out.set(r.id, {
        product: r.product,
        part_notes: notes.map(function (n) { return { part: n[0], name: names.has(n[0]) ? names.get(n[0]) : null, text: n[1] }; }),
        drop_reasons: drops.map(function (n) {
          return { part: n[0], name: names.has(n[0]) ? names.get(n[0]) : null, reason: n[1], words: n[2] };
        })
      });
    });
    return out;
  }

  // PageData._versions
  function versions(ctx) {
    var rs = rows(ctx, 'CHANGES');
    var forked = new Map();
    rs.forEach(function (r) {
      if (r.current && r.idea_id !== null) forked.set(r.idea_id, (forked.get(r.idea_id) || 0) + 1);
    });
    var extras = productFields(ctx, rs);
    var out = rs.map(function (r) {
      return Object.assign({
        id: r.id, sentence: r.sentence, reason: r.reason, signer: r.signer, at: r.at,
        replaces: Sorting().sortedIds(r.replaces), current: !!r.current, idea: r.idea, idea_id: r.idea_id,
        idea_forked: r.idea_id !== null && (forked.get(r.idea_id) || 0) > 1
      }, extras.get(r.id));
    });
    // sorted by (at or "", id), newest first
    out.sort(function (a, b) {
      var x = a.at || '', y = b.at || '';
      return (x === y ? Sorting().cmp(b.id, a.id) : (x < y ? 1 : -1));
    });
    // PageData._log_places: the change log's order is the true order; a version the log holds no change
    // record of goes below every version it does (the sort is stable, so (at, id) order stays among those)
    var place = new Map();
    (ctx.entries || []).forEach(function (e, i) {
      if (e.kind !== 'own' && e.kind !== 'received') return;
      var act = e.record && e.record.action;
      if (!act || typeof act !== 'object' || act.action !== 'change_of_mind') return;
      var st = Labels().parseStatement(act.statement);
      if (st && !place.has(st.version)) place.set(st.version, i);
    });
    out.sort(function (a, b) {
      return (place.has(b.id) ? place.get(b.id) : -1) - (place.has(a.id) ? place.get(a.id) : -1);
    });
    return out;
  }

  // PageData.changes (and _changes)
  function changes(ctx) {
    var vs = versions(ctx);
    var current = vs.filter(function (v) { return v.current; }).length;
    var forkSet = new Set();
    vs.forEach(function (v) { if (v.idea_forked && v.current && v.idea_id) forkSet.add(v.idea_id); });
    var forks = Sorting().sortedIds(forkSet);
    var forkNote = forks.length ? '; ' + plural(forks.length, 'idea') + ' with more than one current version' : '';
    return {
      changes: vs, forked_ideas: forks,
      coverage: 'all ' + plural(vs.length, 'version') + ', newest first (' + current + ' current' + forkNote + ')'
    };
  }

  // PageData._replaced
  function replaced(versionId) {
    return {
      found: true, current: false, version_id: versionId, helpers: [],
      message: versionId + ' is replaced, so it is not sorted; ask about a current version',
      coverage: '0 of 0 helpers sorted: the version is replaced'
    };
  }

  // PageData._helper_answer
  function helperAnswer(a) {
    return {
      id: a.id, name: a.name, tool: a.tool, answer: a.answer, why: a.why, why_text: whyText(a.why), works: a.works,
      heard: a.heard, heard_at: a.heard_at, path: a.path, path_missing: a.path_missing
    };
  }

  // PageData._said_back: {(Agent id, Version id): [cleaned line, its time]} for the lines helpers recorded; empty
  // when the copy's kinds have no SaidBack or no SAID link
  function saidBack(ctx) {
    var out = new Map();
    var kinds = ctx.kinds;
    if (!NOT_DRAWN_KINDS.every(function (k) { return has(kinds.fields, k); }) ||
        !NOT_DRAWN_LINKS.every(function (k) { return has(kinds.links, k); })) return out;
    rows(ctx, 'SAID_BACK').forEach(function (r) { // oldest first, so the newest line of a pair wins
      var line = cleanSaid(r.line);
      if (line !== null) out.set(JSON.stringify([r.agent, r.version]), [line, typeof r.at === 'string' ? r.at : null, r.said]);
    });
    return out;
  }
  function saidOf(said, agent, version) { return said.get(JSON.stringify([agent, version])) || [null, null, null]; }

  // PageData._overturned: {target id: {id, words, by, at}} for the newest Overturn of each Decided or SaidBack
  // item (with said_back, the helper's one line about it, when it recorded one); empty when the copy's kinds have no Overturn or no OVERTURNS link
  function overturned(ctx) {
    var out = new Map();
    if (!has(ctx.kinds.fields, 'Overturn') || !has(ctx.kinds.links, 'OVERTURNS')) return out;
    rows(ctx, 'OVERTURNS').forEach(function (r) { // oldest first, so the newest overturn of a target wins
      out.set(r.target, { id: r.id, words: r.words, by: r.by, at: typeof r.at === 'string' ? r.at : null });
    });
    var pairs = has(ctx.kinds.links, 'OF') ? ctx.kinds.links.OF : [];   // the helper's one line about an overturn, when the kinds hold SaidBack OF Overturn
    if (pairs.some(function (p) { return p[0] === 'SaidBack' && p[1] === 'Overturn'; })) {
      var said = new Map();
      rows(ctx, 'SAID_ABOUT_OVERTURN').forEach(function (r) { said.set(r.id, cleanSaid(r.line)); });   // the newest line of an overturn wins
      out.forEach(function (item) { if (said.get(item.id)) item.said_back = said.get(item.id); });
    }
    return out;
  }

  // PageData._listed: {Agent id: the name of the Person who listed it}; empty when the copy's kinds have no
  // LISTED_BY link
  // pagedata.cannot_hear: the program has no hooks (not in hooks.PROGRAMS) or a person listed the helper; no program keeps the usual waiting
  var HOOK_PROGRAMS = ['claude-code', 'codex', 'opencode'];
  function cannotHear(tool, listed) {
    return !!listed || (!!tool && HOOK_PROGRAMS.indexOf(tool) < 0);
  }

  function listedBy(ctx) {
    var out = new Map();
    if (!has(ctx.kinds.links, 'LISTED_BY')) return out;
    rows(ctx, 'LISTED').forEach(function (r) { out.set(r.agent, r.by); });
    return out;
  }

  // endings.py: a listed helper whose listing a person ended is out of the counts of every change signed after the
  // ending. The order is the change log's (the change's own record saw the ending's), never a clock.
  // endings.records_of: {Agent id: the first record (lowest copy name, then number) that ends its listing}
  function endingRecords(ctx) {
    var L = Labels(), found = new Map();
    ctx.entries.forEach(function (e) {
      if (e.kind !== 'own' && e.kind !== 'received') return;
      var rec = e.record, act = rec && rec.action;
      if (!act || typeof act !== 'object' || act.action !== 'person_statement') return;
      var st = null;
      try { st = JSON.parse(act.statement); } catch (x) { st = null; }
      if (!st || typeof st !== 'object' || st.what !== 'end-listing' || typeof st.agent !== 'string') return;
      var old = found.get(st.agent);
      if (!old || (L.cmp(rec.copy, old.copy) || (rec.seq - old.seq)) < 0) found.set(st.agent, rec);
    });
    return found;
  }

  // PageData._endings: {Agent id: {by, at, rec}} for each listing a person ended; empty when the copy's kinds have no ENDED_BY
  function endedBy(ctx) {
    var out = new Map();
    if (!has(ctx.kinds.links, 'ENDED_BY')) return out;
    var recs = endingRecords(ctx);
    rows(ctx, 'ENDED').forEach(function (r) {
      var rec = recs.get(r.agent) || null;
      out.set(r.agent, { by: r.by, at: rec ? (rec.at === undefined ? null : rec.at) : null, rec: rec });
    });
    return out;
  }

  // endings.signing_record: the first record that signed the version, or null
  function signingRecord(ctx, versionId) {
    var L = Labels(), best = null;
    ctx.entries.forEach(function (e) {
      if (e.kind !== 'own' && e.kind !== 'received') return;
      var rec = e.record, act = rec.action;
      if (act.action !== 'change_of_mind') return;
      var st = L.parseStatement(act.statement);
      if (st && st.version === versionId && (!best || (L.cmp(rec.copy, best.copy) || (rec.seq - best.seq)) < 0)) best = rec;
    });
    return best;
  }

  // endings.out_of: the ended helpers out of this version's counts (a null version, a draft, is after every ending)
  function endedOutOf(ctx, versionId, ended) {
    var out = new Set();
    if (!ended.size) return out;
    var sign = null;
    if (versionId !== null) {
      sign = signingRecord(ctx, versionId);
      if (!sign) return out;
      sign = Object.assign({}, sign, { seen: sign.seen || {} });
    }
    ended.forEach(function (info, agent) {
      if (info.rec && (versionId === null || Labels().saw(sign, info.rec))) out.add(agent);
    });
    return out;
  }

  // endings.leave_out: the sorting without the helpers in `gone`, its coverage counted again
  function leaveOut(res, gone) {
    if (!gone.size) return res;
    var agents = res.agents.filter(function (a) { return !gone.has(a.id); });
    return Object.assign({}, res, {
      agents: agents,
      coverage: { with_work: agents.length, sorted: agents.filter(function (a) { return a.answer; }).length,
                  heard: agents.filter(function (a) { return a.heard; }).length }
    });
  }

  // endings.FINISHED and endings.ACTIVE, word for word (not in web/queries.json: they are not in pagedata.py)
  var FINISHED = 'MATCH (a:Agent)-[:ENDED]->(e:Ended) WHERE NOT EXISTS { MATCH (a)-[:REGISTERED]->(:Session) } ' +
    'RETURN a.id AS agent, max(e.at) AS at ORDER BY agent';
  var ACTIVE = ['MATCH (a:Agent)-[:TOOK]->(w:Work) RETURN a.id AS agent, w.at AS at',
    'MATCH (a:Agent)-[:HEARD]->(h:Heard) RETURN a.id AS agent, h.at AS at'];

  // PageData._finished and endings.finished_in: {Agent id: the time of its latest end} for each finished sub-helper (an
  // ENDED link, no REGISTERED link, its latest end not before its latest dated activity); empty when the copy's kinds lack
  // the ENDED or REGISTERED link or the Ended item
  function finishedBy(ctx) {
    var out = new Map();
    if (!(has(ctx.kinds.links, 'ENDED') && has(ctx.kinds.links, 'REGISTERED') && has(ctx.kinds.fields, 'Ended'))) return out;
    var ends = new Map();
    try {
      ctx.rows(FINISHED, {}).forEach(function (r) { ends.set(r.agent, typeof r.at === 'string' ? r.at : null); });
    } catch (x) { return out; }
    if (!ends.size) return out;
    var last = new Map();
    ACTIVE.forEach(function (q) {
      var got;
      try { got = ctx.rows(q, {}); } catch (x) { return; }
      got.forEach(function (r) {
        if (typeof r.at === 'string' && r.at && (!last.has(r.agent) || r.at > last.get(r.agent))) last.set(r.agent, r.at);
      });
    });
    ends.forEach(function (at, agent) {
      if (!last.has(agent) || (at !== null && at >= last.get(agent))) out.set(agent, at);
    });
    return out;
  }

  // endings.finished_out: the finished sub-helpers out of this sorting's counts (the ones that have not heard the version)
  function finishedOut(res, finished, signed) {
    var out = new Set();
    res.agents.forEach(function (a) { if (finished.has(a.id) && !(signed && a.heard)) out.add(a.id); });
    return out;
  }

  // ---- the first line a helper hears: hooks.py and PageData._openings ----

  var NAME_MAX = 40;   // hooks.NAME_MAX
  // hooks.plain: one line, control characters gone, cut short by characters (code points, as Python counts them)
  function plain(text, n) {
    if (n === undefined) n = NAME_MAX;
    var t = String(text === null || text === undefined || text === '' || text === 0 || text === false ? '' : text)
      .replace(/[\u0000-\u001f\u007f]/g, ' ').split(PY_WHITE).filter(function (x) { return x !== ''; }).join(' ');
    var cps = Array.from(t);
    return cps.length <= n ? t : cps.slice(0, n - 1).join('').replace(PY_SPACE_END, '') + '\u2026';
  }
  // hooks.person_name: a name stored all in lower case starts with a capital
  function personName(name) {
    var n = plain(name === null || name === undefined || name === '' ? 'someone' : name, 60);
    if (n !== n.toLowerCase() || n === n.toUpperCase()) return n;
    var cps = Array.from(n);
    return cps[0].toUpperCase() + cps.slice(1).join('');
  }
  // hooks.local_time: a saved UTC time as HH:MM on this computer's clock, or null when it is missing or unreadable
  function localTime(at) {
    var m = typeof at === 'string' ? /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)Z$/.exec(at) : null;
    if (!m) return null;
    var d = new Date(Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +m[6]));
    if (isNaN(d.getTime()) || d.getUTCMonth() !== m[2] - 1 || d.getUTCDate() !== +m[3] || +m[4] > 23 || +m[5] > 59 || +m[6] > 59) return null;
    return ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2);
  }
  function listOf(names) { return names.length === 1 ? names[0] : names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1]; }
  function some(names) { return names.length <= 3 ? listOf(names) : names.slice(0, 3).join(', ') + ' and ' + (names.length - 3) + ' more'; }   // hooks._some
  function quoted(text) { return '"' + plain(text).replace(/"/g, "'") + '"'; }   // hooks.quoted
  function deepSame(a, b) {
    if (a === b) return true;
    if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return false;
    if (Array.isArray(a) !== Array.isArray(b)) return false;
    var ka = Object.keys(a), kb = Object.keys(b);
    return ka.length === kb.length && ka.every(function (k) { return Object.prototype.hasOwnProperty.call(b, k) && deepSame(a[k], b[k]); });
  }
  function uniq(list) { return list.filter(function (x, i) { return list.indexOf(x) === i; }); }

  // hooks.opening_text
  function openingText(entry) {
    var signer = personName(entry.signer), at = localTime(entry.at), answer = entry.answer;
    if (answer === 'stop') {
      var served = [], roots = [];
      entry.why.forEach(function (w) {
        if (w.way === 'dropped choice' && w.dropped_root_title) {   // only a part this change drops (or one it is under)
          served.push(plain(w.choice_title));
          roots.push(plain(w.dropped_root_title));
        }
      });
      served = uniq(served); roots = uniq(roots);
      if (!served.length) return signer + ' made a change' + (at ? ' at ' + at + '.' : '.') + ' The part your task serves is no longer in the product. Stop.';
      var withs = served.filter(function (x) { return roots.indexOf(x) < 0; });
      var first = listOf(roots) + (roots.length === 1 ? ' was' : ' were') + ' dropped ' + (at ? 'by ' + signer + ' at ' + at : 'by ' + signer);
      var task;
      if (withs.length) {
        first += ', and ' + listOf(withs) + ' with ' + (roots.length === 1 ? 'it' : 'them');
        task = listOf(served) + (served.length === 1 ? ' was' : ' were') + ' your task' + (served.length === 1 ? '' : 's') + '.';
      } else task = served.length === 1 ? 'That was your task.' : 'Those were your tasks.';
      return first + '. ' + task + ' Stop.';
    }
    var made = at ? signer + ' made a change at ' + at + '.' : signer + ' made a change.';
    var plainSentence = answer === 'warning' ? made + ' Your task may be affected.'
      : answer === 'carry on' ? made + ' Your task carries on.' : made;
    var parts, reason = null;
    if (answer === 'carry on') {
      parts = [];
      entry.why.forEach(function (w) { (w.serves || []).forEach(function (s) { if (s) parts.push(plain(s)); }); });
    } else if (answer === 'warning') {
      parts = [];
      for (var i = 0; i < entry.why.length && !reason; i++) {   // the first reason this change really stands behind is the one told
        var w = entry.why[i], serves = uniq((w.serves || []).filter(function (s) { return s; }).map(function (s) { return plain(s); }));
        if (!serves.length) continue;
        if (w.way === 'needs' && w.needed_title) { parts = serves; reason = ['needs', plain(w.needed_title)]; }
        else if (w.way === 'shared file' && w.file) {
          var names = uniq((w.dropped_here || []).filter(function (s) { return s; }).map(function (s) { return plain(s); }));
          if (names.length) { parts = serves; reason = ['shares', quoted(w.file), names]; }
        }
      }
    } else return made;
    parts = uniq(parts);
    if (!parts.length) return plainSentence;
    var one = parts.length === 1, task = (one ? 'Your task, ' : 'Your tasks, ') + some(parts) + ',';
    if (answer === 'carry on') return made + ' ' + task + ' ' + (one ? 'carries' : 'carry') + ' on.';
    var what;
    if (reason[0] === 'needs') what = (one ? 'needs ' : 'need ') + reason[1] + ', which was dropped.';
    else what = (one ? 'shares ' : 'share ') + reason[1] + ' with ' + some(reason[2]) + ', which ' + (reason[2].length === 1 ? 'was' : 'were') + ' dropped.';
    return made + ' ' + task + ' ' + what + ' Check it still makes sense before you go on.';
  }

  // hooks._dropped_root: the part the version drops itself that `choice` is dropped under, or null
  function droppedRoot(below, choice) {
    if (!below.has(choice)) return null;
    var ids = [choice];
    while (below.has(ids[ids.length - 1])) ids.push(below.get(ids[ids.length - 1]).parent);
    return below.get(ids[ids.length - 2]).title;
  }

  // hooks._serves: the titles of the parts the helper's work serves under one reason (null: under a carry-on answer)
  function servesOf(works, why) {
    var titles = [];
    works.forEach(function (work) {
      if (why !== null ? work.why.some(function (x) { return deepSame(x, why); }) : work.answer === 'carry on') {
        work.choices.forEach(function (c) { titles.push(c.title); });
      }
    });
    return uniq(titles);
  }
  // hooks._named_here: what an opening may name for one warning reason, only when THIS version drops it (`below`)
  function namedHere(works, why, below) {
    if (why.way === 'needs') {
      var here = below.has(why.needed);
      return { serves: here && why.choice_title ? [why.choice_title] : [], dropped_here: [] };
    }
    if (why.way === 'shared file') {
      var h = uniq((why.dropped || []).filter(function (d) { return below.has(d.choice); }).map(function (d) { return d.title; }));
      return { serves: h.length ? servesOf(works, why) : [], dropped_here: h };
    }
    return { serves: servesOf(works, why), dropped_here: [] };
  }

  // hooks.version_entry and hooks.fill_entry
  function hookEntry(version, heard, res, below, agentId) {
    var entry = { id: version.id, signer: version.signer, at: version.at, sentence: version.sentence, heard: heard, answer: null, why: [], dropped: [] };
    var me = res.agents.filter(function (a) { return a.id === agentId; })[0];
    entry.dropped = res.dropped.map(function (d) { return { id: d.id, title: d.title }; });
    if (me) {
      entry.answer = me.answer;
      entry.why = me.why.map(function (w) {
        var o = { way: w.way, choice_title: w.choice_title, dropped_root_title: droppedRoot(below, w.choice), file: w.file, needed_title: w.needed_title };
        var n = namedHere(me.works, w, below);
        o.serves = n.serves; o.dropped_here = n.dropped_here;
        return o;
      });
      if (!entry.why.length && me.answer === 'carry on') entry.why = [{ way: 'carries on', serves: servesOf(me.works, null) }];   // the sorting gives a carried-on helper no reason
    }
    return entry;
  }

  // pagedata._LogFacts: the links, the first record of each item and the records that rewrite things, read once from
  // the taken entries of the change log, each with its laptop, its number and what it had seen
  var ANSWER_LINKS = ['NEEDS', 'CHANGED', 'SERVES', 'TOOK', 'HEARD', 'OF'];
  function logFacts(entries) {
    var f = { links: [], items: new Map(), rewrites: [] };
    entries.forEach(function (e) {
      if (e.kind !== 'own' && e.kind !== 'received') return;
      var r = e.record, act = r.action, name = act.action;
      if (name === 'add_link') f.links.push([act.link, act.from_id, act.to_id, r.copy, r.seq]);
      else if (name === 'change_of_mind') {   // a confirmed change writes its needs ("part|needed") as NEEDS links, with the change's own record
        f.rewrites.push([r.copy, r.seq]);
        var st = null;
        try { st = JSON.parse(act.statement); } catch (e) { st = null; }
        if (st && Array.isArray(st.needs)) st.needs.forEach(function (n) {
          var i = typeof n === 'string' ? n.indexOf('|') : -1;
          if (i > 0) f.links.push(['NEEDS', n.slice(0, i), n.slice(i + 1), r.copy, r.seq]);
        });
      }
      else if (name === 'add_item' && act.item_id && !f.items.has(act.item_id)) f.items.set(act.item_id, [r.copy, r.seq, r.seen || {}]);
      else if (name === 'remove_item' || (name === 'remove_link' && ANSWER_LINKS.indexOf(act.link) >= 0)) f.rewrites.push([r.copy, r.seq]);
    });
    return f;
  }
  // pagedata._LogFacts.hearing: the record that added the Heard item of this helper for this version
  function hearingOf(f, agent, version) {
    var ids = new Set();
    f.links.forEach(function (l) { if (l[0] === 'HEARD' && l[1] === agent) ids.add(l[2]); });
    for (var i = 0; i < f.links.length; i++) {
      var l = f.links[i];
      if (l[0] === 'OF' && ids.has(l[1]) && l[2] === version && f.items.has(l[1])) return f.items.get(l[1]);
    }
    return null;
  }
  // pagedata._before: whether a record was on the hearing laptop when it heard
  function before(copy, seq, h) { return copy === h[0] ? seq < h[1] : seq <= (h[2][copy] || 0); }

  // pagedata._same_as_heard
  function sameAsHeard(f, agent, version, answer, why) {
    var h = hearingOf(f, agent, version);
    if (!h || f.rewrites.some(function (r) { return !before(r[0], r[1], h); })) return false;
    var old = f.links.filter(function (l) { return before(l[3], l[4], h); });
    var own = new Set();
    old.forEach(function (l) { if (l[0] === 'TOOK' && l[1] === agent) own.add(l[2]); });
    var serves = old.filter(function (l) { return l[0] === 'SERVES' && own.has(l[1]); });
    if (answer === null || answer === undefined) return true;   // no work serves a part now, so none did then: its words were the same
    if (!serves.length) return false;
    if (answer === 'carry on') return true;
    var servedChoice = function (c) { return serves.some(function (l) { return l[2] === c; }); };
    function held(w) {
      if (w.way === 'dropped choice') return servedChoice(w.choice);
      if (w.way === 'needs') {
        if (!servedChoice(w.choice)) return false;
        var seen = new Set([w.choice]), todo = [w.choice];
        while (todo.length) {
          var x = todo.pop();
          old.forEach(function (l) { if (l[0] === 'NEEDS' && l[1] === x && !seen.has(l[2])) { seen.add(l[2]); todo.push(l[2]); } });
        }
        return seen.has(w.needed);
      }
      if (w.way === 'shared file') {
        var mine = new Set(), ownWorks = new Set(serves.map(function (l) { return l[1]; }));
        old.forEach(function (l) { if (l[0] === 'CHANGED' && ownWorks.has(l[1])) mine.add(l[2]); });
        return (w.dropped || []).some(function (d) {
          var theirs = new Set();
          old.forEach(function (l) { if (l[0] === 'SERVES' && l[2] === d.choice) theirs.add(l[1]); });
          return old.some(function (l) { return l[0] === 'CHANGED' && theirs.has(l[1]) && mine.has(l[2]); });
        });
      }
      return false;
    }
    return answer === 'stop' ? why.every(held) : why.some(held);
  }

  // PageData._openings: {Agent id: the first line that helper hears for this version, or null for a helper that
  // has heard and the change log does not show the line is what it heard}
  function openings(ctx, res) {
    var S = Sorting(), vid = res.version.id, below = S.droppedUnder(ctx, vid), hear = new Map(), out = {};
    var facts = logFacts(ctx.entries), raw = new Map();
    res.agents.forEach(function (a) { raw.set(a.id, a); });
    S.heard(ctx, vid).forEach(function (r) { hear.set(r.agent, r); });
    rows(ctx, 'AGENTS').forEach(function (a) {
      var h = hear.get(a.id), entry = hookEntry(res.version, !!(h && h.heard), res, below, a.id), me = raw.get(a.id);
      out[a.id] = entry.heard && !sameAsHeard(facts, a.id, vid, entry.answer, me ? me.why : []) ? null : openingText(entry);
    });
    return out;
  }

  // PageData._change_sorted
  function changeSorted(ctx, versionId) {
    var res;
    try {
      res = Sorting().sortVersion(ctx, versionId);
    } catch (e) {
      if (e && e.name === 'ValueError') {
        if (e.message.indexOf('is replaced') >= 0) return replaced(versionId);
        throw NotFound('no change with the id ' + Sorting().pyRepr(versionId));
      }
      throw e;
    }
    res = leaveOut(res, endedOutOf(ctx, versionId, endedBy(ctx)));   // a listing that ended before this change was signed is out of its counts
    res = leaveOut(res, finishedOut(res, finishedBy(ctx), true));   // so is a finished sub-helper that has not heard it
    var helpers = res.agents.map(helperAnswer);
    var said = saidBack(ctx), over = overturned(ctx), listedIds = listedBy(ctx);
    var cannot = helpers.filter(function (h) { return !h.heard && cannotHear(h.tool, listedIds.has(h.id)); }).length;
    helpers.forEach(function (h) {
      var s = saidOf(said, h.id, versionId);
      h.said = s[0];
      h.said_at = s[1];
      h.said_id = s[2];
      h.said_overturned = over.has(s[2]) ? over.get(s[2]) : null;
    });
    var c = res.coverage;
    return {
      found: true, current: true, version: res.version, fork: res.fork, current_versions: res.current_versions,
      dropped: res.dropped.map(function (d) { return { id: d.id, title: d.title }; }),
      helpers: helpers, opening: openings(ctx, res),
      coverage: c.sorted + ' of ' + c.with_work + ' helpers with work sorted; ' + c.heard + ' of ' + c.with_work +
        ' have heard ' + versionId + (cannot ? '; ' + cannot + ' cannot hear' : ''),
      counts: Object.assign({}, c, { cannot_hear: cannot })
    };
  }

  // PageData._add_built: give each helper `built` and `built_before_heard`; returns the coverage words
  function addBuilt(found, entries, versionId) {
    var L = Labels(), got = null;
    try {
      got = L.labelsOf(entries, versionId);
    } catch (e) {
      if (!(e && e.isLabelError)) throw e;
    }
    found.helpers.forEach(function (h) {
      var titles = new Map(h.works.map(function (w) { return [w.id, w.title]; }));
      h.built = (got ? got.labels : []).filter(function (w) { return w.agent === h.id; }).map(function (w) {
        return { work: w.work, title: titles.has(w.work) ? titles.get(w.work) : w.work, label: w.label };
      });
      h.built_before_heard = h.built.filter(function (b) { return b.label === L.BEFORE_HEARD; }).length;
    });
    if (got === null) return 'no pieces of work labelled: the change log has no record of this change';
    return got.coverage() + ' labelled';
  }

  // pagedata._laptops_of: each laptop whose records the change log holds, and whether it had the version;
  // returns [laptops, coverage words]
  function laptopsOf(taken, versionId, at) {
    var L = Labels(), signing = [];
    taken.forEach(function (rec) {
      var act = rec.action;
      if (act.action !== 'change_of_mind') return;
      var st = L.parseStatement(act.statement);
      if (st && st.version === versionId) signing.push(rec);
    });
    var names = Sorting().sortedIds(new Set(taken.map(function (r) { return r.copy; })));
    var words = plural(names.length, 'laptop') + ' found in ' + plural(taken.length, 'log record') + ' read';
    if (!signing.length) {
      return [[], 'no laptops listed: the change log has no record of this change (' + words + ')'];
    }
    var sign = signing.reduce(function (m, r) { return (L.cmp(r.copy, m.copy) || (r.seq - m.seq)) < 0 ? r : m; });
    var out = names.map(function (name) {
      if (name === sign.copy) return { copy: name, signed_here: true, has_it_at: at };
      var heard = taken.filter(function (r) { return r.copy === name && L.saw(r, sign); });
      var first = heard.length ? heard.reduce(function (m, r) { return r.seq < m.seq ? r : m; }) : null;
      return { copy: name, signed_here: false, has_it_at: first ? first.at : null };
    });
    out.sort(function (a, b) {
      return ((!a.signed_here) - (!b.signed_here)) || ((a.has_it_at === null) - (b.has_it_at === null)) ||
        L.cmp(a.has_it_at || '', b.has_it_at || '') || L.cmp(a.copy, b.copy);
    });
    return [out, words];
  }

  // ---- researchstate.py: the notes a change cites (the page's change answer carries them) ----

  var STANCES = ['supports', 'contradicts', 'concerns'];
  var KIND_ORDER = ['ScoringLine', 'Choice', 'Version', 'Idea'];

  // researchstate.kinds_have_notes
  function kindsHaveNotes(kinds) {
    function pair(link, a, b) {
      return has(kinds.links, link) && kinds.links[link].some(function (p) { return p[0] === a && p[1] === b; });
    }
    return has(kinds.fields, 'ResearchNote') && pair('NOTED', 'Agent', 'ResearchNote') &&
      ['SUPPORTS', 'CONTRADICTS', 'CONCERNS'].every(function (s) { return pair(s, 'ResearchNote', 'Choice'); }) &&
      pair('REPLACES', 'ResearchNote', 'ResearchNote') && pair('BASED_ON', 'Version', 'ResearchNote');
  }

  function researchRows(ctx, name, params) { return ctx.rows(ctx.queries.researchstate[name], params || {}); }

  function addedBy(r) {
    if (r.adder === null) return null;
    if (r.adder_kind === 'Person') return { kind: 'person', id: r.adder, name: r.adder_name, tool: null, person: null };
    return { kind: 'helper', id: r.adder, name: r.adder_name, tool: r.tool, person: r.person };
  }

  function droppedWords(name, cut, partId) {
    if (cut === null) return name + ', which this note supports, is no longer part of the idea.';
    var who = cut.signer ? ' by ' + cut.signer : '';
    var nested = cut.cut_part === partId ? '' : ' with ' + (cut.cut_title || cut.cut_part);
    return name + ', which this note supports, was dropped' + nested + who + '.';
  }

  // researchstate.read_notes: the notes newest first, each as GET /api/research gives it (without `saved`)
  function readNotes(ctx) {
    var L = Labels(), S = Sorting();
    if (!kindsHaveNotes(ctx.kinds)) return [];
    var byId = new Map();
    researchRows(ctx, 'NOTES').forEach(function (r) { if (!byId.has(r.id)) byId.set(r.id, r); });
    var links = new Map();
    researchRows(ctx, 'LINKS').forEach(function (r) {
      if (!links.has(r.note)) links.set(r.note, []);
      links.get(r.note).push({ id: r.id, kind: r.kind, name: r.name, stance: r.stance.toLowerCase(), dropped: false });
    });
    var all = [];
    links.forEach(function (ls) { ls.forEach(function (l) { all.push(l); }); });
    var parts = S.sortedIds(new Set(all.filter(function (l) { return l.kind === 'Choice'; }).map(function (l) { return l.id; })));
    var cuts = new Map();
    if (parts.length) {
      var live = new Set(S.liveChoices(ctx).map(function (c) { return c.id; }));
      var gone = parts.filter(function (p) { return !live.has(p); });
      all.forEach(function (l) { if (l.kind === 'Choice') l.dropped = gone.indexOf(l.id) >= 0; });
      (gone.length ? researchRows(ctx, 'CUT_OF', { ids: gone }) : []).forEach(function (c) {
        if (!cuts.has(c.part)) cuts.set(c.part, []);
        cuts.get(c.part).push(c);
      });
    }
    var cited = new Map();
    researchRows(ctx, 'CITED_BY').forEach(function (r) {
      if (!cited.has(r.note)) cited.set(r.note, []);
      cited.get(r.note).push({ version: r.version, signer: r.signer, at: r.at, sentence: r.sentence });
    });
    var olderOf = new Map(), newerOf = new Map();
    researchRows(ctx, 'REPLACED').forEach(function (r) {
      if (!olderOf.has(r.newer)) olderOf.set(r.newer, r.older);
      newerOf.set(r.older, { id: r.newer, title: r.title, read: r.read });
    });
    var notes = [];
    byId.forEach(function (n) {
      var mine = (links.get(n.id) || []).slice().sort(function (a, b) {
        var ka = KIND_ORDER.indexOf(a.kind), kb = KIND_ORDER.indexOf(b.kind);
        return (STANCES.indexOf(a.stance) - STANCES.indexOf(b.stance)) || ((ka < 0 ? 9 : ka) - (kb < 0 ? 9 : kb)) || L.cmp(a.id, b.id);
      });
      var flags = [];
      mine.forEach(function (l) {
        if (l.dropped && l.stance === 'supports') {
          var found = cuts.get(l.id) || [];
          var cut = found.length ? found.slice().sort(function (a, b) {
            return (a.distance - b.distance) || L.cmp(a.at || '', b.at || '') || L.cmp(a.version, b.version);
          })[0] : null;
          flags.push({ kind: 'part-dropped', words: droppedWords(l.name, cut, l.id), at: cut && cut.at ? cut.at : null });
        }
      });
      var newer = newerOf.has(n.id) ? newerOf.get(n.id) : null;
      if (newer) flags.push({ kind: 'source-replaced', words: 'Read again on ' + newer.read + ': replaced by "' + newer.title + '".', at: null });
      notes.push({ id: n.id, title: n.title, summary: n.summary, address: n.address, sha256: n.sha256, read: n.read, at: n.at,
                   added_by: addedBy(n), links: mine, cited_by: cited.get(n.id) || [],
                   replaces: olderOf.has(n.id) ? olderOf.get(n.id) : null, replaced_by: newer, flags: flags });
    });
    return notes.sort(function (a, b) { return L.cmp(b.at || '', a.at || '') || L.cmp(b.id, a.id); });
  }

  // researchstate.based_on
  function basedOn(notes, versionId) {
    return notes.filter(function (n) { return n.cited_by.some(function (c) { return c.version === versionId; }); })
      .map(function (n) { return { id: n.id, title: n.title, summary: n.summary, address: n.address, read: n.read, flags: n.flags }; });
  }

  // researchstate.linked_by_helpers
  function linkedByHelpers(notes, versionId) {
    var out = [];
    notes.forEach(function (n) {
      n.links.forEach(function (l) {
        if (l.kind === 'Version' && l.id === versionId) {
          out.push({ id: n.id, title: n.title, added_by: n.added_by ? n.added_by.name : null, stance: l.stance });
        }
      });
    });
    return out;
  }

  // PageData.change (and _change)
  function change(ctx, versionId) {
    var found = changeSorted(ctx, versionId);
    var mine = rows(ctx, 'CHANGES').filter(function (r) { return r.id === versionId; });
    if (mine.length) Object.assign(found, productFields(ctx, mine).get(versionId));
    var entries = ctx.entries;
    var taken = entries.filter(function (e) { return e.kind === 'own' || e.kind === 'received'; }).map(function (e) { return e.record; });
    var lap = laptopsOf(taken, versionId, mine.length ? mine[0].at : null);
    found.laptops = lap[0];
    var builtNote = addBuilt(found, entries, versionId);
    var notes = readNotes(ctx);
    found.based_on = basedOn(notes, versionId);
    found.linked_by_helpers = linkedByHelpers(notes, versionId);
    if (entries.length) found.coverage += '; ' + lap[1] + '; ' + builtNote; // an empty log has nothing to cover
    return found;
  }

  // ---- helpers ----

  // PageData._laptops: {Agent id: the copy whose change-log record added it}, from the log's first such record
  // among the records this copy took; a listed helper's is the copy its listing names
  function laptops(ctx) {
    var found = new Map();
    ctx.entries.forEach(function (e) {
      if (e.kind !== 'own' && e.kind !== 'received') return;
      var rec = e.record, act = rec && rec.action;
      if (act && typeof act === 'object' && act.action === 'person_statement') {
        var st = null;
        try { st = JSON.parse(act.statement); } catch (x) { st = null; }
        if (st && typeof st === 'object' && st.what === 'list-helper' && typeof st.agent === 'string' &&
            typeof st.copy === 'string' && !found.has(st.agent)) found.set(st.agent, st.copy);
        return;
      }
      if (act && typeof act === 'object' && act.action === 'add_item' && act.kind === 'Agent' &&
          typeof act.item_id === 'string' && typeof rec.copy === 'string' && !found.has(act.item_id)) {
        found.set(act.item_id, rec.copy);
      }
    });
    return found;
  }

  // PageData.helpers (and _helpers)
  function helpers(ctx) {
    var S = Sorting();
    var agents = rows(ctx, 'AGENTS');
    var works = new Map(); // agent -> Map work id -> work
    S.run(ctx, 'WORKS').forEach(function (r) {
      if (r.work === null) return;
      if (!works.has(r.agent)) works.set(r.agent, new Map());
      var mine = works.get(r.agent);
      if (!mine.has(r.work)) mine.set(r.work, { id: r.work, title: r.work_title, at: null, choices: [] });
      if (r.choice !== null) mine.get(r.work).choices.push({ id: r.choice, title: r.choice_title });
    });
    var seen = new Map();
    rows(ctx, 'WORK_TIMES').forEach(function (r) {
      var mine = works.get(r.agent);
      if (mine && mine.has(r.work)) mine.get(r.work).at = r.at;
      seen.set(r.agent, newest(seen.has(r.agent) ? seen.get(r.agent) : null, r.at));
    });
    rows(ctx, 'HEARD_TIMES').forEach(function (r) {
      seen.set(r.agent, newest(seen.has(r.agent) ? seen.get(r.agent) : null, r.at));
    });
    var lap = laptops(ctx);
    var current = S.currentVersions(ctx).map(function (v) { return v.id; });
    var heard = new Map();
    current.forEach(function (v) {
      var m = new Map();
      S.heard(ctx, v).forEach(function (r) { m.set(r.agent, r); });
      heard.set(v, m);
    });
    var said = saidBack(ctx), over = overturned(ctx), listed = listedBy(ctx);
    var ended = endedBy(ctx), outOf = new Map(), finished = finishedBy(ctx);
    current.forEach(function (v) { outOf.set(v, endedOutOf(ctx, v, ended)); });
    var out = agents.map(function (a) {
      var info = ended.get(a.id);
      return {
        id: a.id, name: a.name, tool: a.tool, person: a.person !== null && a.person !== undefined ? a.person : (listed.has(a.id) ? listed.get(a.id) : null),
        laptop: lap.has(a.id) ? lap.get(a.id) : null,
        listed_by: listed.has(a.id) ? listed.get(a.id) : null,
        ended: info ? { by: info.by, at: info.at, out_of: current.filter(function (v) { return outOf.get(v).has(a.id); }) } : null,
        // a finished sub-helper is out of each current version it has not heard
        finished: finished.has(a.id) ? { at: finished.get(a.id), out_of: current.filter(function (v) { var h = heard.get(v).get(a.id); return !(h && h.heard); }) } : null,
        works: works.has(a.id) ? Array.from(works.get(a.id).values()) : [],
        heard: current.map(function (v) {
          var h = heard.get(v).get(a.id), s = saidOf(said, a.id, v);
          return { version: v, heard: !!(h && h.heard), at: h && h.heard ? h.at : null, said: s[0], said_at: s[1], said_id: s[2], said_overturned: over.has(s[2]) ? over.get(s[2]) : null };
        }),
        last_seen: seen.has(a.id) ? seen.get(a.id) : null
      };
    });
    var pool = current.map(function (v) {
      return out.filter(function (h) { return !(h.ended && h.ended.out_of.indexOf(v) >= 0) && !(h.finished && h.finished.out_of.indexOf(v) >= 0); });
    });
    var counts = current.map(function (v, i) {
      return pool[i].filter(function (h) { return h.heard[i].heard; }).length + ' of ' + pool[i].length + ' have heard ' + v;
    }).join(', ');
    var cannotN = out.filter(function (h) {
      return !h.heard.some(function (x) { return x.heard; }) && cannotHear(h.tool, h.listed_by !== null) &&
        !(h.ended && current.length && current.every(function (v) { return h.ended.out_of.indexOf(v) >= 0; })) &&
        !(h.finished && current.length && current.every(function (v) { return h.finished.out_of.indexOf(v) >= 0; }));
    }).length;
    if (cannotN) counts += '; ' + cannotN + ' cannot hear';
    // last seen counts the work taken and the changes heard; a sub-helper's resume mark (a Heard with no OF) counts too
    return {
      helpers: out,
      last_seen_note: 'Last seen covers only work taken and changes heard; the files a hook records as changed and ' +
        'other steps are not counted, so a helper may be working without showing it here.',
      coverage: out.length + ' of ' + out.length + ' helpers' + (counts ? '; ' + counts : '')
    };
  }

  // ---- the graph ----

  // pagedata._parts_of: each choice that is kept, new or dropped by the version (docs/page-data.md). The
  // answer is an object; its keys are listed in id order.
  function partsOf(ctx, versionId, replacesList) {
    var S = Sorting();
    var now = new Set(S.liveUnder(ctx, versionId).found.keys());
    var before = new Set();
    replacesList.forEach(function (r) { S.liveUnder(ctx, r).found.forEach(function (_, k) { before.add(k); }); });
    var gone = new Set(Array.from(S.droppedUnder(ctx, versionId).keys()).filter(function (c) { return before.has(c); }));
    var parts = {};
    S.sortedIds(now).forEach(function (c) { parts[c] = before.has(c) ? 'kept' : 'new'; });
    var all = new Set();
    before.forEach(function (c) { if (!now.has(c)) all.add(c); });
    gone.forEach(function (c) { if (!now.has(c)) all.add(c); });
    S.sortedIds(all).forEach(function (c) { parts[c] = 'dropped'; });
    return parts;
  }

  // PageData._parts
  function parts(ctx, versionId) {
    var v = versions(ctx).filter(function (x) { return x.id === versionId; })[0];
    return partsOf(ctx, versionId, v ? v.replaces : []);
  }

  // PageData.graph (and _graph)
  function graph(ctx, versionId) {
    if (versionId === undefined) versionId = null;
    var S = Sorting(), kinds = ctx.kinds;
    var kindNames = S.sortedIds(Object.keys(kinds.fields).filter(function (k) { return NOT_DRAWN_KINDS.indexOf(k) < 0 && ROOM_KINDS.indexOf(k) < 0 && PIN_KINDS.indexOf(k) < 0 && QUESTION_KINDS.indexOf(k) < 0; }));
    var linkNames = S.sortedIds(Object.keys(kinds.links).filter(function (k) { return NOT_DRAWN_LINKS.indexOf(k) < 0 && ROOM_LINKS.indexOf(k) < 0 && PIN_LINKS.indexOf(k) < 0 && QUESTION_LINKS.indexOf(k) < 0; }));
    var itemRows = rows(ctx, 'GRAPH_ITEMS', { kinds: kindNames });
    var linkRows = rows(ctx, 'GRAPH_LINKS', { links: linkNames, kinds: kindNames });
    // the crew's and the talk box's Agents are no helpers (docs/crew.md): the Graph leaves them out, with every link to them
    itemRows = itemRows.filter(function (r) {
      return !(r.labels.indexOf('Agent') >= 0 && r.props && NON_HELPER_TOOLS.indexOf(r.props.tool) >= 0);
    });
    var known = new Set(itemRows.map(function (r) { return r.id; }));
    var items = itemRows.map(function (r) {
      return { id: r.id, kind: r.labels.filter(function (l) { return has(kinds.fields, l); })[0], name: display(r.props, r.id) };
    });
    var edges = linkRows.filter(function (r) { return known.has(r.from_id) && known.has(r.to_id); })
      .map(function (r) { return { from: r.from_id, to: r.to_id, link: r.link }; });
    // a Heard of nothing is a resumed sub-helper's mark (hooks.resume_item_id), not something heard: no lone dot
    var of = new Set(edges.filter(function (e) { return e.link === 'OF'; }).map(function (e) { return e.from; }));
    var marks = new Set(items.filter(function (i) { return i.kind === 'Heard' && !of.has(i.id); }).map(function (i) { return i.id; }));
    if (marks.size) {
      items = items.filter(function (i) { return !marks.has(i.id); });
      edges = edges.filter(function (e) { return !marks.has(e.from) && !marks.has(e.to); });
    }
    var out = {
      items: items, links: edges, version: versionId, paths: [], parts: {},
      coverage: 'all ' + plural(items.length, 'item') + ' and ' + plural(edges.length, 'link') + ' of the ' + kinds.name + ' kinds'
    };
    if (versionId === null) return out;
    var res;
    try {
      res = S.sortVersion(ctx, versionId);
    } catch (e) {
      if (e && e.name === 'ValueError') {
        if (e.message.indexOf('is replaced') >= 0) {
          out.message = versionId + ' is replaced, so no light runs from it';
          out.parts = parts(ctx, versionId);
          out.coverage += '; no paths: the version is replaced';
          return out;
        }
        throw NotFound('no change with the id ' + S.pyRepr(versionId));
      }
      throw e;
    }
    out.parts = parts(ctx, versionId);
    var gone = endedOutOf(ctx, versionId, endedBy(ctx));
    if (gone.size) {   // a listing that ended before this change was signed has no part in it: no helper, no task of its own
      out.items = out.items.filter(function (i) { return !gone.has(i.id); });
      out.links = out.links.filter(function (e) { return !gone.has(e.from) && !gone.has(e.to); });
      out.coverage = 'all ' + plural(out.items.length, 'item') + ' and ' + plural(out.links.length, 'link') + ' of the ' + kinds.name +
        ' kinds; ' + plural(gone.size, 'ended listing') + ' left out';
    }
    res = leaveOut(res, gone);
    var done = finishedOut(res, finishedBy(ctx), true);   // a finished sub-helper that has not heard it has no light: left out too
    if (done.size) {
      var over = new Set();   // their end records go with them: no lone dot
      out.links.forEach(function (e) { if (e.link === 'ENDED' && done.has(e.from)) over.add(e.to); });
      out.items = out.items.filter(function (i) { return !done.has(i.id) && !over.has(i.id); });
      out.links = out.links.filter(function (e) { return !done.has(e.from) && !done.has(e.to) && !over.has(e.to); });
      out.coverage = 'all ' + plural(out.items.length, 'item') + ' and ' + plural(out.links.length, 'link') + ' of the ' + kinds.name +
        ' kinds; ' + (gone.size ? plural(gone.size, 'ended listing') + ' and ' : '') + plural(done.size, 'finished sub-helper') + ' left out';
      res = leaveOut(res, done);
    }
    res.agents.forEach(function (a) {
      out.paths.push({ helper: a.id, name: a.name, answer: a.answer, lit: !!a.heard, heard_at: a.heard_at, path: a.path });
    });
    var lit = out.paths.filter(function (p) { return p.lit; }).length;
    out.coverage += '; ' + out.paths.length + ' of ' + out.paths.length + ' helpers with a path, ' + lit + ' lit and ' +
      (out.paths.length - lit) + ' dark';
    return out;
  }

  A.copies = copies;
  A.changes = changes;
  A.change = change;
  A.helpers = helpers;
  A.graph = graph;
  A.cleanSaid = cleanSaid;
  A.overturned = function (ctx) { return Array.from(overturned(ctx).entries()); };   // for tests/test_overturned_said_back.py
  A.openingLogic = { logFacts: logFacts, sameAsHeard: sameAsHeard };   // for tests/test_opening_log_rule.py
  if (typeof module !== 'undefined' && module.exports) module.exports = A;
})(typeof window !== 'undefined' ? window : globalThis);
