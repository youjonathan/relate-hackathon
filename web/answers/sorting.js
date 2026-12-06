/* What one signed version means for each helper, in the browser: a port of the read side of
   src/gatekeeper/sorting.py (docs/sorting.md). Each function takes the replay's context `ctx`
   (`ctx.rows(cypher, params)` and `ctx.queries`, the Cypher texts of web/queries.json) where Python takes a
   connection. `what_if` is not ported. A classic script: it sets RelateAnswers.Sorting (and module.exports
   when node loads it). */
(function (root) {
  'use strict';

  var A = root.RelateAnswers = root.RelateAnswers || {};

  var SHORT = 40;
  var DRAFT_ID = 'draft-version';
  var MAX_NEEDS_STEPS = 10000; // a safety stop; the spread ends by itself when nothing new is found
  var SERIOUS = { 'stop': 3, 'warning': 2, 'carry on': 1 };

  // Python's str ordering (by code point)
  function cmp(a, b) {
    var x = Array.from(a), y = Array.from(b), n = Math.min(x.length, y.length);
    for (var i = 0; i < n; i++) {
      var p = x[i].codePointAt(0), q = y[i].codePointAt(0);
      if (p !== q) return p < q ? -1 : 1;
    }
    return x.length === y.length ? 0 : (x.length < y.length ? -1 : 1);
  }
  // sorted(list of str)
  function sortedIds(list) { return Array.from(list).sort(cmp); }
  // sorting._dropped_in_order: [choice, work, title] triples by choice then work
  function droppedInOrder(list) {
    return list.slice().sort(function (a, b) { return cmp(a[0], b[0]) || cmp(a[1], b[1]); });
  }
  // Python's str.rstrip() white space
  var PY_SPACE_END = new RegExp('[\\t\\n\\v\\f\\r\\x1c-\\x1f \\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]+$');

  // sorting.short
  function short(text, n) {
    if (n === undefined) n = SHORT;
    text = text || '';
    var cps = Array.from(text);
    return cps.length <= n ? text : cps.slice(0, n - 1).join('').replace(PY_SPACE_END, '') + '…';
  }

  // sorting.run: one named query of web/queries.json
  function run(ctx, name, params) {
    return ctx.rows(ctx.queries.sorting[name], params || {});
  }

  // sorting.current_versions
  function currentVersions(ctx) { return run(ctx, 'CURRENT_VERSIONS'); }

  // sorting._spread: one link at a time until nothing new turns up. Returns {found: Map id -> {title, parent},
  // runs}.
  function spread(ctx, step, params, roots, first) {
    var found = new Map(), runs = 0, frontier;
    if (first !== undefined && first !== null) {
      run(ctx, first, params).forEach(function (r) {
        if (!found.has(r.id)) found.set(r.id, { title: r.title, parent: r.parent });
      });
      runs += 1;
      frontier = sortedIds(found.keys());
    } else {
      frontier = sortedIds(roots);
    }
    var seen = new Set(roots);
    found.forEach(function (_, k) { seen.add(k); });
    while (frontier.length && runs < MAX_NEEDS_STEPS) {
      var added = new Map();
      run(ctx, step, Object.assign({}, params, { frontier: frontier })).forEach(function (r) {
        if (!seen.has(r.id) && !added.has(r.id)) added.set(r.id, { title: r.title, parent: r.parent });
      });
      runs += 1;
      added.forEach(function (v, k) { seen.add(k); found.set(k, v); });
      frontier = sortedIds(added.keys());
    }
    return { found: found, runs: runs };
  }

  // sorting.live_under: {found, runs}
  function liveUnder(ctx, versionId) { return spread(ctx, 'LIVE_STEP', { v: versionId }, [versionId]); }

  // sorting.live_choices: one row per choice and current version it is live under
  function liveChoices(ctx, spreads) {
    var rows = [];
    if (!spreads) {
      spreads = new Map();
      currentVersions(ctx).forEach(function (v) { spreads.set(v.id, liveUnder(ctx, v.id).found); });
    }
    spreads.forEach(function (found, version) {
      found.forEach(function (f, c) { rows.push({ id: c, title: f.title, version: version, top: f.parent === version }); });
    });
    return rows.sort(function (a, b) { return cmp(a.id, b.id) || cmp(a.version, b.version); });
  }

  // sorting.dropped_under: Map id -> {title, parent}
  function droppedUnder(ctx, versionId) {
    return spread(ctx, 'DROPPED_STEP', { v: versionId }, [], 'DROPS_OF').found;
  }

  // sorting._live_ids
  function liveIds(ctx) {
    return sortedIds(new Set(liveChoices(ctx).map(function (r) { return r.id; })));
  }

  // sorting.needs_reach: {found, runs} of the choices that need one of the start choices
  function needsReach(ctx, start) { return spread(ctx, 'NEEDS_STEP', {}, sortedIds(start)); }

  // sorting.heard
  function heard(ctx, versionId) { return run(ctx, 'HEARD', { v: versionId }); }

  // sorting._key: a comparison, shortest first; ties broken by item ids
  function keyCmp(a, b) {
    if (a.links.length !== b.links.length) return a.links.length - b.links.length;
    var x = a.items.map(function (i) { return i.id; }), y = b.items.map(function (i) { return i.id; });
    return listCmp(x, y);
  }
  function listCmp(x, y) {
    var n = Math.min(x.length, y.length);
    for (var i = 0; i < n; i++) { var c = cmp(x[i], y[i]); if (c) return c; }
    return x.length - y.length;
  }

  // sorting._item
  function item(id, kind, name) { return { id: id, kind: kind, name: name || id }; }
  // sorting._link
  function link(name, from, to) { return { link: name, from: from, to: to }; }

  // sorting._up: start, its parent, that one's parent, ... up to the root a spread began from
  function up(found, start) {
    var ids = [start];
    while (found.has(ids[ids.length - 1])) ids.push(found.get(ids[ids.length - 1]).parent);
    return ids;
  }

  // sorting._part_of_path: the path c, ..., version, each link in its real direction
  function partOfPath(ids, titles) {
    var items = ids.slice(0, -1).map(function (i) { return item(i, 'Choice', titles.get(i)); });
    items.push(item(ids[ids.length - 1], 'Version', null));
    var links = [];
    for (var i = 0; i < ids.length - 1; i++) links.push(link('PART_OF', ids[i], ids[i + 1]));
    return { items: items, links: links };
  }

  // sorting._drop_path: the path version, DROPS, choice, ..., c from ids [c, ..., d, version]
  function dropPath(ids, titles) {
    ids = ids.slice().reverse();
    var items = [item(ids[0], 'Version', null)].concat(ids.slice(1).map(function (i) { return item(i, 'Choice', titles.get(i)); }));
    var links = [link('DROPS', ids[0], ids[1])];
    for (var i = 1; i < ids.length - 1; i++) links.push(link('PART_OF', ids[i + 1], ids[i]));
    return { items: items, links: links };
  }

  // the tuples of sorting._Fates.entries compare as Python compares them: flag, length, then the ids
  function entryCmp(a, b) {
    if (a[0] !== b[0]) return a[0] ? 1 : -1;
    if (a[1] !== b[1]) return a[1] - b[1];
    return listCmp(a[2], b[2]);
  }

  // sorting._Fates: for choices that are not live, which version dropped each, or left it out, and the path
  // back. Walks the REPLACES history from the current versions one link at a time.
  function Fates(ctx, current, first, titles, live) {
    this.ctx = ctx;
    this.titles = titles;
    this.runs = 0;
    this.live = new Map(live); // version -> Map choice -> {title, parent}; filled in as the walk needs it
    this.drops = new Map();
    var entries = [];
    for (var i = 0; i < current.length; i++) {
      var cv = current[i];
      var got = spread(ctx, 'REPLACES_STEP', {}, [cv]);
      this.runs += got.runs;
      var us = [cv].concat(sortedIds(got.found.keys()));
      for (var j = 0; j < us.length; j++) {
        var ids = up(got.found, us[j]).reverse(); // cv, ..., u
        entries.push([cv !== first, ids.length - 1, ids]);
      }
    }
    this.entries = entries.sort(entryCmp);
    this.cache = new Map();
  }
  Fates.prototype._live = function (u) {
    if (!this.live.has(u)) this.live.set(u, liveUnder(this.ctx, u).found);
    return this.live.get(u);
  };
  Fates.prototype._drops = function (u) {
    if (!this.drops.has(u)) this.drops.set(u, droppedUnder(this.ctx, u));
    return this.drops.get(u);
  };
  // the draft repeats the drops of the version it replaces; those belong to that version
  Fates.prototype._repeated = function (u, choice) {
    var self = this;
    return u === DRAFT_ID && self.entries.some(function (e) {
      return e[2].length === 2 && e[2][0] === DRAFT_ID && self._drops(e[2][1]).has(choice);
    });
  };
  Fates.prototype.of = function (choice) {
    if (!this.cache.has(choice)) this.cache.set(choice, this._find(choice));
    return this.cache.get(choice);
  };
  Fates.prototype._find = function (choice) {
    for (var n = 0; n < this.entries.length; n++) {
      var k = this.entries[n][1], ids = this.entries[n][2], u = ids[ids.length - 1];
      var chainItems = ids.map(function (v) { return item(v, 'Version', null); });
      var chainLinks = [];
      for (var i = 0; i < k; i++) chainLinks.push(link('REPLACES', ids[i], ids[i + 1]));
      if (this._live(u).has(choice)) {
        if (k === 0) continue;
        var best = partOfPath(up(this._live(u), choice), this.titles);
        return { kind: 'left out', version: ids[k - 1],
                 items: chainItems.concat(best.items.slice().reverse().slice(1)),
                 links: chainLinks.concat(best.links.slice().reverse()) };
      }
      if (this._drops(u).has(choice) && !this._repeated(u, choice)) {
        var b2 = dropPath(up(this._drops(u), choice), this.titles);
        return { kind: 'dropped', version: u, items: chainItems.concat(b2.items.slice(1)), links: chainLinks.concat(b2.links) };
      }
    }
    return null;
  };
  Fates.prototype.info = function (choice) {
    var f = this.of(choice);
    return f ? { kind: f.kind, version: f.version } : { kind: 'none', version: null };
  };

  // sorting._join
  function join(head, items, links) {
    if (head === null) return null;
    return { items: head.items.concat(items), links: head.links.concat(links) };
  }

  // deep equality of two plain JSON values, as Python's == on dicts and lists (keys in any order)
  function same(a, b) {
    if (a === b) return true;
    if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return false;
    if (Array.isArray(a) !== Array.isArray(b)) return false;
    var ka = Object.keys(a), kb = Object.keys(b);
    if (ka.length !== kb.length) return false;
    return ka.every(function (k) { return Object.prototype.hasOwnProperty.call(b, k) && same(a[k], b[k]); });
  }

  // a ValueError of sorting.py: the message is what Python says
  function ValueError(message) {
    var e = new Error(message);
    e.name = 'ValueError';
    return e;
  }

  // sorting.sort_version: the whole sorting for one current version, as {version, current_versions, fork,
  // dropped, agents, coverage, needs_runs, live_runs, history_runs}. Throws ValueError (as Python does) for a
  // version that is not there or is replaced.
  function sortVersion(ctx, versionId) {
    var info = run(ctx, 'VERSION', { v: versionId });
    if (!info.length) throw ValueError('no version ' + pyRepr(versionId));
    if (!info[0].current) throw ValueError('version ' + pyRepr(versionId) + ' is replaced, so it is not current');
    var version = {};
    ['id', 'sentence', 'at', 'signer', 'idea'].forEach(function (k) { version[k] = info[0][k]; });
    var current = currentVersions(ctx);
    var curIds = current.map(function (v) { return v.id; });
    var spreads = new Map(), liveRuns = 0;
    curIds.forEach(function (v) {
      var got = liveUnder(ctx, v);
      spreads.set(v, got.found);
      liveRuns += got.runs;
    });
    var liveRows = liveChoices(ctx, spreads);
    var live = sortedIds(new Set(liveRows.map(function (r) { return r.id; })));
    var dropped = droppedChoicesFor(ctx, versionId, live);
    var nonlive = new Map();
    run(ctx, 'NON_LIVE_CHOICES', { live: live }).forEach(function (r) { nonlive.set(r.id, r.title); });
    var titles = new Map(nonlive);
    liveRows.forEach(function (r) { titles.set(r.id, r.title); });

    // every Agent with each Work it took (a Work taken by several Agents is listed under each)
    var agents = new Map(), works = new Map(), workTitles = new Map();
    run(ctx, 'WORKS').forEach(function (r) {
      var ag = agents.get(r.agent);
      if (!ag) { ag = { id: r.agent, name: r.agent_name, tool: r.tool, works: [] }; agents.set(r.agent, ag); }
      if (r.work === null) return;
      workTitles.set(r.work, r.work_title);
      var key = r.agent + '\u0000' + r.work;
      var w = works.get(key);
      if (!w) {
        w = { id: r.work, title: r.work_title, choices: [], answer: null, why: [] };
        works.set(key, w);
        ag.works.push(w);
      }
      if (r.choice !== null) w.choices.push({ id: r.choice, title: r.choice_title });
    });

    var stopRows = run(ctx, 'STOPS', { live: live });
    var carryRows = run(ctx, 'CARRY_ON', { live: live });
    var nonFiles = new Map();
    run(ctx, 'FILES_OF_NON_LIVE', { live: live }).forEach(function (r) { nonFiles.set(r.file_id, droppedInOrder(r.dropped)); });
    var fileRows = run(ctx, 'FILES_OF_LIVE', { live: live }).filter(function (r) { return nonFiles.has(r.file_id); });
    var needsGot = needsReach(ctx, sortedIds(nonlive.keys()));
    var reach = needsGot.found;
    var needsRows = carryRows.filter(function (r) { return reach.has(r.choice); });

    // how each choice that is not live went out, and the paths back from the current versions
    var fates = new Fates(ctx, curIds, versionId, titles, spreads);

    var paths = new Map(); // agent -> Map answer -> candidate paths
    var seenWhy = new Set();

    function note(answer, agent, work, why, path) {
      var w = works.get(agent + '\u0000' + work);
      if (w.answer === null || SERIOUS[answer] > SERIOUS[w.answer]) w.answer = answer;
      if (why !== null) {
        var key = JSON.stringify([agent, work, answer, why.way, why.choice === undefined ? null : why.choice,
                                  why.needed === undefined ? null : why.needed, why.file === undefined ? null : why.file]);
        if (!seenWhy.has(key)) {
          seenWhy.add(key);
          w.why.push(Object.assign({ answer: answer }, why));
        }
      }
      if (path !== null) {
        if (!paths.has(agent)) paths.set(agent, new Map());
        if (!paths.get(agent).has(answer)) paths.get(agent).set(answer, []);
        paths.get(agent).get(answer).push(path);
      }
    }

    function tail(agent, work, choice) {
      return [[item(work, 'Work', workTitles.get(work)), item(agent, 'Agent', agents.get(agent).name)],
              [link('SERVES', work, choice), link('TOOK', agent, work)]];
    }

    stopRows.forEach(function (r) {
      var f = fates.of(r.choice), t = tail(r.agent, r.work, r.choice);
      note('stop', r.agent, r.work,
           { way: 'dropped choice', choice: r.choice, choice_title: titles.get(r.choice), fate: fates.info(r.choice) },
           join(f, t[0], t[1]));
    });

    var infoCache = new Map();
    function fateInfo(choice) {
      if (!infoCache.has(choice)) infoCache.set(choice, fates.info(choice));
      return infoCache.get(choice);
    }

    var filePairs = new Map();
    fileRows.forEach(function (r) {
      var fid = r.file_id;
      if (!filePairs.has(fid)) {
        var far = Math.pow(10, 6);
        filePairs.set(fid, nonFiles.get(fid).map(function (d) {
          var f = fates.of(d[0]);
          return [f ? f.links.length : far, d[0], d[1], d[2]];
        }).sort(function (a, b) {
          return (a[0] - b[0]) || cmp(a[1], b[1]) || cmp(a[2], b[2]) || cmp(a[3] === null ? '' : a[3], b[3] === null ? '' : b[3]);
        }));
      }
      var pairs = filePairs.get(fid).filter(function (p) { return p[2] !== r.work; });
      if (!pairs.length) return;
      var dc = pairs[0][1], dw = pairs[0][2], dwt = pairs[0][3];
      var head = fates.of(dc), path = null;
      if (head !== null) {
        path = join(head, [item(dw, 'Work', dwt), item(fid, 'File', r.file), item(r.work, 'Work', workTitles.get(r.work)),
                           item(r.agent, 'Agent', agents.get(r.agent).name)],
                    [link('SERVES', dw, dc), link('CHANGED', dw, fid), link('CHANGED', r.work, fid), link('TOOK', r.agent, r.work)]);
      }
      var droppedList = pairs.slice().sort(function (a, b) { return cmp(a[1], b[1]); }).map(function (p) {
        return { choice: p[1], title: titles.get(p[1]), work: p[3], fate: fateInfo(p[1]) };
      });
      note('warning', r.agent, r.work, { way: 'shared file', file: r.file, dropped: droppedList }, path);
    });

    needsRows.forEach(function (r) {
      var chain = [], cur = r.choice;
      while (reach.has(cur)) { cur = reach.get(cur).parent; chain.push(cur); }
      var end = chain[chain.length - 1];
      var head = fates.of(end), path = null;
      if (head !== null) {
        var mids = chain.slice(0, -1).reverse(); // from the needed choice back toward this one
        var ids = [end].concat(mids, [r.choice]);
        var items = ids.slice(1).map(function (c) { return item(c, 'Choice', titles.get(c)); });
        var links = [];
        for (var i = 0; i < ids.length - 1; i++) links.push(link('NEEDS', ids[i + 1], ids[i]));
        var t = tail(r.agent, r.work, r.choice);
        path = join(head, items.concat(t[0]), links.concat(t[1]));
      }
      note('warning', r.agent, r.work,
           { way: 'needs', choice: r.choice, choice_title: titles.get(r.choice), needed: end, needed_title: titles.get(end),
             through: chain.length - 1, fate: fates.info(end) }, path);
    });

    carryRows.forEach(function (r) {
      var under = curIds.filter(function (v) { return spreads.get(v).has(r.choice); }).sort(function (a, b) {
        return ((a !== versionId) - (b !== versionId)) || (up(spreads.get(a), r.choice).length - up(spreads.get(b), r.choice).length) || cmp(a, b);
      });
      var path = null;
      if (under.length) {
        var best = partOfPath(up(spreads.get(under[0]), r.choice), titles), t = tail(r.agent, r.work, r.choice);
        path = { items: best.items.slice().reverse().concat(t[0]), links: best.links.slice().reverse().concat(t[1]) };
      }
      note('carry on', r.agent, r.work, null, path);
    });

    var hear = new Map();
    heard(ctx, versionId).forEach(function (r) { hear.set(r.agent, r); });
    var out = [];
    Array.from(agents.values()).filter(function (a) { return a.works.length; })
      .sort(function (a, b) { return cmp(a.id, b.id); }).forEach(function (ag) {
        var answers = ag.works.map(function (w) { return w.answer; }).filter(function (x) { return x; });
        var answer = null;
        answers.forEach(function (x) { if (answer === null || SERIOUS[x] > SERIOUS[answer]) answer = x; });
        var why = [];
        if (answer) {
          ag.works.forEach(function (w) {
            w.why.forEach(function (entry) {
              if (entry.answer === answer && !why.some(function (e) { return same(e, entry); })) why.push(entry);
            });
          });
        }
        var path = null;
        var mine = paths.has(ag.id) ? paths.get(ag.id).get(answer) : undefined;
        if (answer && mine && mine.length) path = mine.reduce(function (m, p) { return keyCmp(p, m) < 0 ? p : m; });
        var h = hear.get(ag.id) || { heard: false, at: null };
        out.push({ id: ag.id, name: ag.name, tool: ag.tool, answer: answer, why: why, works: ag.works,
                   heard: !!h.heard, heard_at: h.heard ? h.at : null, path: path,
                   path_missing: !!((answer === 'stop' || answer === 'warning') && path === null) });
      });
    var cover = { with_work: out.length, sorted: out.filter(function (a) { return a.answer; }).length,
                  heard: out.filter(function (a) { return a.heard; }).length };
    return { version: version, current_versions: current, fork: current.length > 1, dropped: dropped, agents: out,
             coverage: cover, needs_runs: needsGot.runs, live_runs: liveRuns, history_runs: fates.runs };
  }

  // sorting.dropped_choices: the choices the version drops that are not live after it
  function droppedChoicesFor(ctx, versionId, live) {
    var gone = new Set(live), under = droppedUnder(ctx, versionId), out = [];
    sortedIds(under.keys()).forEach(function (c) {
      if (!gone.has(c)) out.push({ id: c, title: under.get(c).title });
    });
    return out;
  }

  // Python's repr of a str (the form in the page server's messages)
  function pyRepr(s) {
    var q = s.indexOf("'") >= 0 && s.indexOf('"') < 0 ? '"' : "'";
    var body = Array.from(s).map(function (ch) {
      var c = ch.codePointAt(0);
      if (ch === '\\') return '\\\\';
      if (ch === q) return '\\' + q;
      if (ch === '\n') return '\\n';
      if (ch === '\r') return '\\r';
      if (ch === '\t') return '\\t';
      if (c < 0x20 || c === 0x7f) return '\\x' + ('0' + c.toString(16)).slice(-2);
      return ch;
    }).join('');
    return q + body + q;
  }

  var Sorting = {
    SHORT: SHORT, DRAFT_ID: DRAFT_ID, SERIOUS: SERIOUS, ValueError: ValueError,
    short: short, run: run, cmp: cmp, sortedIds: sortedIds, pyRepr: pyRepr,
    currentVersions: currentVersions, liveUnder: liveUnder, liveChoices: liveChoices, droppedUnder: droppedUnder,
    droppedChoices: function (ctx, versionId, live) { return droppedChoicesFor(ctx, versionId, live === undefined || live === null ? liveIds(ctx) : live); },
    needsReach: needsReach, heard: heard, sortVersion: sortVersion
  };
  A.Sorting = Sorting;
  if (typeof module !== 'undefined' && module.exports) module.exports = Sorting;
})(typeof window !== 'undefined' ? window : globalThis);
