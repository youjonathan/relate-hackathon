// The Research screen (docs/app-screens.md): the team's shared research notes, each with where it was read, who added
// it, what it supports, the signed changes that cite it and what to watch for. It reads GET /api/research and writes
// nothing. Every text from the server is set as text, never as markup; an address is a link only when it is http or
// https. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc, ico = U.ico, ICON = U.ICON;

  var EVERY_MS = 3000;       // the answer is read again this often while the screen is shown
  var FINGERPRINT_SHOWN = 12;
  var KIND_WORD = { ScoringLine: 'scoring line', Choice: 'part', Version: 'change', Idea: 'idea' };

  var S = null;              // the shown screen's state; null when it is not shown
  var listeners = null;

  function fresh() { return { ans: null, watch: null, seeOpen: false, scrolled: null }; }

  // ---- small helpers ----
  function localTimes(t) {   // a UTC time inside a server line is shown as the person's own time of day
    return String(t == null ? '' : t).replace(/\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ/g, function (m) { return U.clockTime(m) || m; });
  }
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

  function sourceHtml(n) {
    var bits = [], link = safeLink(n.address);
    if (n.address) {
      bits.push(link ? '<a class="lk" href="' + esc(link) + '" target="_blank" rel="noopener noreferrer">' + esc(n.address) + '</a>' : esc(n.address));
    }
    if (n.read) bits.push('read on ' + esc(n.read));
    if (n.sha256) {
      bits.push('fingerprint <span class="rs-fp">' + esc(String(n.sha256).slice(0, FINGERPRINT_SHOWN)) + '</span>');
      bits.push(n.saved ? 'page saved on this laptop' : 'page not on this laptop');
    }
    return bits.length ? '<div class="rs-src">' + bits.join('<span class="rs-sep">\u00b7</span>') + '</div>' : '';
  }

  var STANCES = [['supports', 'Supports'], ['contradicts', 'Contradicts'], ['concerns', 'About']];
  function linksHtml(n) {   // the note's links, grouped by stance; only the groups that have links
    var list = n.links || [], h = '';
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
      return '<div class="rs-flag"><span class="dot hollow attn"></span><span>' + esc(localTimes(f.words)) + '</span></div>';
    }).join('');
  }

  function cardHtml(n, hit) {
    return '<div class="rs-card' + (hit ? ' rs-hit' : '') + '" id="rs-n-' + esc(n.id) + '" data-note="' + esc(n.id) + '">' +
      '<div class="rs-title">' + esc(n.title) + '</div>' +
      '<div class="rs-sum">' + esc(n.summary) + '</div>' + sourceHtml(n) +
      '<div class="rs-by s12 t3">' + addedBy(n) + '</div>' +
      linksHtml(n) + citedHtml(n) + flagsHtml(n) + '</div>';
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
      'An AI helper saves one with this command.</span>' +
      (a.command ? '<div class="rs-code">' + esc(a.command) + '</div>' : '') + '</div>';
  }

  function html(ctx) {
    var a = S.ans;
    if (!a) return '<div class="rs-wrap"></div>';
    var h = '<div class="rs-wrap" id="rs-wrap"><div class="rs-col"><div class="rs-name">Research</div><div id="rs-crew"></div>';
    if (a.kinds === false) {
      h += '<div class="rs-plain">This copy\u2019s kinds have no research notes yet. Run ./start: it offers the newer kinds file.</div>';
      return h + '</div></div>';
    }
    var notes = a.notes || [], open = ctx && ctx.params && ctx.params[0] ? ctx.params[0] : null;
    if (!notes.length) h += emptyHtml(a);
    else {
      h += '<div class="s12 t3 rs-note">' + esc(U.plural(notes.length, 'note', 'notes')) + ', newest first.</div><div class="rs-list">';
      notes.forEach(function (n) { h += cardHtml(n, open === n.id); });
      h += '</div>';
    }
    return h + seeHtml(a.queries) + '</div></div>';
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
    var n = e.target && e.target.closest ? e.target.closest('[data-rs]') : null;
    if (n && S && n.getAttribute('data-rs') === 'see-toggle') S.seeOpen = !S.seeOpen;
  }

  var def = {
    built: true, nav: 'research',
    topbar: function () { return '<div class="crumb"><span>Research</span></div><span class="grow"></span>' + U.topRight('Search'); },
    mount: function (el, ctx) {
      S = fresh();
      var mine = S;
      S.watch = App.watch('/api/research', EVERY_MS, function (json) { if (S === mine) S.ans = json; });
      S.ans = S.watch.last();
      listeners = [['click', onClick]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
    },
    draw: function (el, ctx) {
      if (!S) return;
      var out = html(ctx);
      if (el._html !== out) {
        var box = el.querySelector ? el.querySelector('.rs-wrap') : null, scroll = box ? box.scrollTop : 0;
        U.setHtml(el, out);
        var again = el.querySelector ? el.querySelector('.rs-wrap') : null;
        if (again && scroll) again.scrollTop = scroll;   // a redraw keeps the scroll position
      }
      toNote(ctx);
    },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      if (S && S.watch) S.watch.stop();
      S = null;
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    safeLink: safeLink
  };
  App.screen('research', def);
})();
