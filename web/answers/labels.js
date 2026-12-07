/* The three labels of a piece of work against a signed version, in the browser: a port of
   src/gatekeeper/labels.py (docs/labels.md), worked out from the change log's entries alone. A classic
   script: it sets RelateAnswers.Labels (and module.exports when node loads it). */
(function (root) {
  'use strict';

  var A = root.RelateAnswers = root.RelateAnswers || {};

  var BEFORE_CHANGE = 'built before the change';
  var BEFORE_HEARD = 'built before it heard';
  var AFTER_HEARD = 'built after it heard';
  var LABELS = [BEFORE_CHANGE, BEFORE_HEARD, AFTER_HEARD];
  var TAKEN = ['own', 'received']; // log entries whose record was applied
  var ITEM_ID = /^[a-z][a-z0-9-]{0,63}$/;
  var HELPER_NAME = /^[a-z][a-z0-9-]{0,63}$/;
  var CHANGE_WHAT = 'change of mind';
  var BASE_KEYS = ['what', 'person', 'copy', 'version', 'idea', 'sentence', 'reason', 'replaces', 'stays', 'goes', 'adds'];
  var OPTIONAL_KEYS = ['idea_title', 'product', 'part_notes', 'drop_reasons', 'needs', 'based_on'];

  // labels.LabelError
  function LabelError(message) {
    var e = new Error(message);
    e.name = 'LabelError';
    e.isLabelError = true;
    return e;
  }

  // Python's str ordering (by code point) for the two strings
  function cmp(a, b) {
    var x = Array.from(a), y = Array.from(b), n = Math.min(x.length, y.length);
    for (var i = 0; i < n; i++) {
      var p = x[i].codePointAt(0), q = y[i].codePointAt(0);
      if (p !== q) return p < q ? -1 : 1;
    }
    return x.length === y.length ? 0 : (x.length < y.length ? -1 : 1);
  }

  // changes.parse_statement: the parts of a change statement the labels and the laptops read, or null where
  // Python raises ChangeError (the canonical-form and length checks are not repeated: the entries are ones
  // the gatekeeper already took)
  function parseStatement(text) {
    var d;
    if (typeof text !== 'string') return null;
    try { d = JSON.parse(text); } catch (e) { return null; }
    if (d === null || typeof d !== 'object' || Array.isArray(d)) return null;
    if (d.what !== CHANGE_WHAT) return null;
    var keys = Object.keys(d);
    for (var i = 0; i < BASE_KEYS.length; i++) if (keys.indexOf(BASE_KEYS[i]) < 0) return null;
    for (var j = 0; j < keys.length; j++) if (BASE_KEYS.indexOf(keys[j]) < 0 && OPTIONAL_KEYS.indexOf(keys[j]) < 0) return null;
    var textKeys = ['person', 'copy', 'version', 'idea', 'sentence', 'reason', 'replaces'];
    for (var k = 0; k < textKeys.length; k++) if (typeof d[textKeys[k]] !== 'string') return null;
    if (!HELPER_NAME.test(d.person) || !HELPER_NAME.test(d.copy)) return null;
    if (!ITEM_ID.test(d.version) || !ITEM_ID.test(d.idea)) return null;
    if (d.replaces && !ITEM_ID.test(d.replaces)) return null;
    var ideaTitle = null;
    if ('idea_title' in d) {
      if (typeof d.idea_title !== 'string' || d.replaces || !d.idea_title.trim()) return null;
      ideaTitle = d.idea_title;
    }
    function ids(v) {
      if (!Array.isArray(v) || !v.every(function (x) { return typeof x === 'string' && ITEM_ID.test(x); })) return null;
      return new Set(v).size === v.length ? v.slice() : null;
    }
    var stays = ids(d.stays), goes = ids(d.goes);
    if (!stays || !goes) return null;
    if (!Array.isArray(d.adds)) return null;
    var adds = [];
    for (var m = 0; m < d.adds.length; m++) {
      var entry = d.adds[m];
      if (typeof entry !== 'string') return null;
      var a = entry.indexOf('|'), b = a < 0 ? -1 : entry.indexOf('|', a + 1);
      if (b < 0) return null;
      var add = { id: entry.slice(0, a), parent: entry.slice(a + 1, b), title: entry.slice(b + 1) };
      if (!ITEM_ID.test(add.id) || !ITEM_ID.test(add.parent) || !add.title.trim()) return null;
      adds.push(add);
    }
    return { person: d.person, copy: d.copy, version: d.version, idea: d.idea, idea_title: ideaTitle,
             replaces: d.replaces, stays: stays, goes: goes, adds: adds };
  }

  // records.saw
  function saw(record, other) {
    if (other.copy === record.copy) return other.seq < record.seq;
    var got = Object.prototype.hasOwnProperty.call(record.seen, other.copy) ? record.seen[other.copy] : 0;
    return got >= other.seq;
  }

  // labels._order, as a comparison
  function orderCmp(a, b) { return cmp(a.copy, b.copy) || (a.seq - b.seq); }

  // labels._Records: what the accepted records say about items and links, read once
  function Records(entries) {
    var self = this;
    self.kindOf = new Map();
    self.added = new Map(); // item id -> the record that added it
    self.links = []; // {link, from, to, rec}
    self.signed = new Map(); // version -> {rec, st}
    self.listed = new Map(); // a listed helper's work -> its agent
    self.ended = []; // {agent, rec}: the record that ends a listing
    entries.forEach(function (e) {
      if (TAKEN.indexOf(e.kind) < 0) return;
      var rec = e.record, act = rec.action;
      switch (act.action) {
        case 'add_item':
        case 'add_if_absent':
          if (act.item_id) self._item(act.item_id, act.kind, rec);
          break;
        case 'add_link':
          self.links.push({ link: act.link, from: act.from_id, to: act.to_id, rec: rec });
          break;
        case 'change_of_mind': {
          var st = parseStatement(act.statement);
          if (st) self._change(st, rec);
          break;
        }
        case 'person_statement': {   // a listed helper's task is a piece of work under the idea: counted, never labelled (docs/labels.md)
          var listing = null;
          try { listing = JSON.parse(act.statement); } catch (x) { listing = null; }
          if (listing && typeof listing === 'object' && listing.what === 'end-listing' && typeof listing.agent === 'string') {
            self.ended.push({ agent: listing.agent, rec: rec });   // the listing's task has no builder from here on (docs/listed-helpers.md)
          }
          if (listing && typeof listing === 'object' && listing.what === 'list-helper' && typeof listing.work === 'string' &&
              typeof listing.part === 'string') {
            self.links.push({ link: 'SERVES', from: listing.work, to: listing.part, rec: rec });
            if (typeof listing.agent === 'string') self.listed.set(listing.work, listing.agent);
          }
          break;
        }
      }
    });
  }
  Records.prototype._item = function (id, kind, rec) {
    if (!this.added.has(id) || orderCmp(rec, this.added.get(id)) < 0) {
      this.added.set(id, rec);
      this.kindOf.set(id, kind);
    }
  };
  Records.prototype._change = function (st, rec) {
    var self = this;
    self.signed.set(st.version, { rec: rec, st: st });
    if (st.idea_title !== null) self._item(st.idea, 'Idea', rec);
    self._item(st.version, 'Version', rec);
    self.links.push({ link: 'OF', from: st.version, to: st.idea, rec: rec });
    st.stays.forEach(function (c) { self.links.push({ link: 'PART_OF', from: c, to: st.version, rec: rec }); });
    st.adds.forEach(function (a) {
      self._item(a.id, 'Choice', rec);
      self.links.push({ link: 'PART_OF', from: a.id, to: a.parent, rec: rec });
    });
  };
  Records.prototype.targets = function (link, source) {
    var out = new Set();
    this.links.forEach(function (l) { if (l.link === link && l.from === source) out.add(l.to); });
    return Array.from(out).sort(cmp);
  };
  Records.prototype.sources = function (link, target) {
    var out = new Set();
    this.links.forEach(function (l) { if (l.link === link && l.to === target) out.add(l.from); });
    return Array.from(out).sort(cmp);
  };

  // labels._idea_of
  function ideaOf(rs, version) {
    if (!rs.signed.has(version)) {
      throw LabelError(version + " is not a version signed by a change in this copy's change log");
    }
    return rs.signed.get(version).st.idea;
  }

  // labels._choices_under: every choice with a PART_OF path to some version of the idea
  function choicesUnder(rs, idea) {
    var frontier = rs.sources('OF', idea).filter(function (v) { return rs.kindOf.get(v) === 'Version'; });
    var found = new Set();
    while (frontier.length) {
      var next = [];
      frontier.forEach(function (node) {
        rs.sources('PART_OF', node).forEach(function (c) {
          if (!found.has(c)) { found.add(c); next.push(c); }
        });
      });
      frontier = next;
    }
    return found;
  }

  // labels._taker: the agent of the first TOOK record for the work (lowest copy name, then number)
  function taker(rs, work) {
    var took = rs.links.filter(function (l) { return l.link === 'TOOK' && l.to === work; });
    if (!took.length) return null;
    var best = took.reduce(function (m, t) { return (orderCmp(t.rec, m.rec) || cmp(t.from, m.from)) < 0 ? t : m; });
    return best.from;
  }

  // labels._heard_before
  function heardBefore(rs, rw, agent, version) {
    var hs = rs.targets('HEARD', agent);
    for (var i = 0; i < hs.length; i++) {
      var h = hs[i], item = rs.added.get(h);
      if (rs.kindOf.get(h) !== 'Heard' || !item || !saw(rw, item)) continue;
      var heard = rs.links.some(function (l) { return l.link === 'HEARD' && l.from === agent && l.to === h && saw(rw, l.rec); });
      var of = rs.links.some(function (l) { return l.link === 'OF' && l.from === h && l.to === version && saw(rw, l.rec); });
      if (heard && of) return true;
    }
    return false;
  }

  // labels._label
  function labelOf(rs, work, version) {
    ideaOf(rs, version);
    var rv = rs.signed.get(version).rec;
    var rw = rs.added.has(work) ? rs.added.get(work) : null;
    if (rw === null || rs.kindOf.get(work) !== 'Work') {
      throw LabelError(work + " is not a piece of work in this copy's change log");
    }
    var agent = taker(rs, work), label;
    if (saw(rv, rw)) label = BEFORE_CHANGE;
    else if (agent !== null && heardBefore(rs, rw, agent, version)) label = AFTER_HEARD;
    else label = BEFORE_HEARD;
    return { work: work, agent: agent, label: label };
  }

  // labels.label_of: the label of one piece of work against one signed version
  function labelOfWork(entries, workId, versionId) {
    return labelOf(new Records(entries), workId, versionId).label;
  }

  // labels.Labelled.coverage
  function coverage(found) {
    var n = found.labels.length;
    if (found.total === 0) return "no pieces of work under this version's idea";
    var what = found.total === 1 ? 'piece' : 'pieces';
    return n === found.total ? 'all ' + found.total + ' ' + what + ' of work' : n + ' of ' + found.total + ' pieces of work';
  }

  // labels.labels_of: a label for every piece of work under the version's idea, sorted by work id.
  // The result is {version, labels: [{work, agent, label}], total, coverage()}.
  function labelsOf(entries, versionId) {
    var rs = new Records(entries);
    var idea = ideaOf(rs, versionId);
    var choices = choicesUnder(rs, idea);
    var works = new Set(), signed = rs.signed.get(versionId);
    // a listed helper's task whose listing ended before this version was signed is not counted for it
    function gone(w) {
      return !!signed && rs.listed.has(w) && rs.ended.some(function (x) { return x.agent === rs.listed.get(w) && saw(signed.rec, x.rec); });
    }
    rs.links.forEach(function (l) {
      if (l.link !== 'SERVES' || !choices.has(l.to) || gone(l.from)) return;
      var kind = rs.kindOf.has(l.from) ? rs.kindOf.get(l.from) : (l.from.indexOf('work-') === 0 ? 'Work' : null);
      if (kind === 'Work') works.add(l.from);
    });
    var sorted = Array.from(works).sort(cmp);
    var out = sorted.filter(function (w) { return rs.added.has(w); }).map(function (w) { return labelOf(rs, w, versionId); });
    var found = { version: versionId, labels: out, total: sorted.length };
    found.coverage = function () { return coverage(found); };
    return found;
  }

  var Labels = {
    BEFORE_CHANGE: BEFORE_CHANGE, BEFORE_HEARD: BEFORE_HEARD, AFTER_HEARD: AFTER_HEARD, LABELS: LABELS,
    LabelError: LabelError, parseStatement: parseStatement, saw: saw, cmp: cmp,
    labelOf: labelOfWork, labelsOf: labelsOf
  };
  A.Labels = Labels;
  if (typeof module !== 'undefined' && module.exports) module.exports = Labels;
})(typeof window !== 'undefined' ? window : globalThis);
