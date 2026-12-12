// The shared compare view (switches `pins` and `pins_options`): App.compare.html(spec, opts) draws one COMPARE (the
// answer's `compare` of GET /api/design/<round id>, or a message's `compare` in Talk): a small greyed "Now" picture, then
// the versions side by side at equal widths, each picture kept at its own aspect ratio. Each version has its number, its
// title, "Pick this" while a pick is open, "Pin a note" (a link to the version's picture on the Pins screen) and its changed
// files folded. The advised version carries a quiet mark and its why is one line under the row. A box "Mix them in words"
// sends a mix. After a pick the picked version is outlined and the others are dimmed with "Kept on <branch>"; a mix shows
// its words. opts.compact draws the same layout smaller (the Talk dock). opts.stage draws the Design screen's stage: no heading,
// the versions in one row as large as fits, the advised one outlined with its why above the row (opts.who names the helper),
// "Use this" on each tile, no "Pin a note", no files and no mix box. App.compare.attach(root) puts one delegated click
// and input listener on root (once): a press posts {n} or {words} to the spec's pick_url, the buttons wait while it runs,
// a refusal shows its plain reason, a success redraws the app and tells whoever asked through onPicked. keepPics(root, redraw) keeps the pictures already drawn across a redraw that rewrites root's markup. Every text from the
// server is set through esc, never as markup. A classic script that registers with window.App.
(function () {
  'use strict';

  var esc = App.util.esc;

  // stand-in words (picks page)
  var W = {
    versions: ['1 version', ' versions'],
    now: 'Now',
    none: 'No picture was taken; the changed files are below.',
    pick: 'Pick this',
    use: 'Use this',
    stagePick: '’s pick: ',
    fallbackWho: 'All-Nighter',
    note: 'Pin a note',
    files: 'Files',
    noFiles: 'No changed files listed',
    advised: '’s pick',
    picked: 'Picked',
    keptOn: 'Kept on ',
    kept: 'Kept',
    mixed: 'Mixed: ',
    mixLabel: 'Mix them in words',
    mixPh: 'For example: the left side of 1 and the right side of 3',
    send: 'Send',
    sending: 'Sending…',
    notSent: 'That did not go through: ',
    unreached: 'The server could not be reached.',
    server: 'The server answered ',
    look: 'Look closer at version '
  };

  var MIX_MAX = 500;
  var words = {};       // the mix box's words by round id, kept across redraws
  var busy = {};        // round ids with a pick on its way
  var errs = {};        // the plain reason a pick was refused, by round id
  var heard = [];       // onPicked listeners

  function num(v) { var n = Number(v); return isFinite(n) && n > 0 ? n : 0; }
  function safeUrl(u) { return /^(\/|https?:)/.test(String(u || '')) ? String(u) : ''; }
  function list(x) { return Array.isArray(x) ? x : []; }

  function frame(url, w, h, badge) {
    var src = safeUrl(url), W0 = num(w), H0 = num(h);
    var inner = src
      ? '<img class="cv-img" alt="" src="' + esc(src) + '"' + (W0 && H0 ? ' style="aspect-ratio:' + W0 + ' / ' + H0 + '"' : '') + '>'
      : '<div class="cv-nopic s12 t3">' + esc(W.none) + '</div>';
    return '<div class="cv-frame">' + inner + '</div>';
  }

  function nowTile(now) {
    return '<div class="cv-tile cv-now">' + frame(now.url, now.width, now.height, '') +
      '<div class="cv-label s12 t3">' + esc(now.label || W.now) + '</div></div>';
  }

  function filesFold(files, branch) {   // `branch`, when given, is the fold's first line
    var fs = list(files);
    if (!fs.length && !branch) return '';
    return '<details class="cv-files"><summary class="s12 t2">' + esc(W.files) + ' <span class="t3">' + fs.length + '</span></summary><ul class="cv-flist s12 t2">' +
      (branch ? '<li class="cv-branch">' + esc(branch) + '</li>' : '') + fs.map(function (f) { return '<li>' + esc(f) + '</li>'; }).join('') + '</ul></details>';
  }

  function itemTile(spec, it, ctx) {
    var cls = 'cv-tile cv-item cv-' + (it.state === 'picked' ? 'picked' : it.state === 'kept' ? 'kept' : 'open') + (ctx.advised === Number(it.n) ? ' cv-advised' : '');
    var h = '<div class="' + cls + '" data-cv-n="' + esc(it.n) + '"' + (ctx.stage ? ' tabindex="0" role="button" aria-label="' + esc(W.look + it.n + ': ' + it.title) + '"' : '') + '>';   // the stage's tile opens the large view (design-zoom.js)
    var num = it.label != null && it.label !== '' ? it.label : it.n;
    h += (num !== '' && num != null ? '<span class="cv-badge">' + esc(num) + '</span>' : '') + frame(it.url, it.width, it.height);
    h += '<div class="cv-title">' + esc(it.title) + '</div>';
    if (ctx.advised === Number(it.n)) h += '<div class="cv-mark s12">' + esc(ctx.who + W.advised) + '</div>';
    if (it.state === 'picked') h += '<div class="cv-state cv-state-picked s12">' + esc(W.picked) + '</div>';
    else if (it.state === 'kept' && spec.pick) h += '<div class="cv-state cv-state-kept s12 t3">' + esc(it.branch && !ctx.stage ? W.keptOn + it.branch : W.kept) + '</div>';
    var acts = '';
    if (spec.can_pick && !spec.pick) {
      acts += '<button type="button" class="btn sm pri cv-pick" data-cv-pick="' + esc(it.n) + '" data-cv-id="' + esc(spec.id) + '" data-cv-url="' + esc(spec.pick_url) + '"' + (ctx.busy ? ' disabled' : '') + '>' + esc(ctx.stage ? W.use : W.pick) + '</button>';
    }
    if (it.picture && !ctx.stage) acts += '<a class="cv-note s12" href="#/pins/' + esc(encodeURIComponent(it.picture)) + '">' + esc(W.note) + '</a>';
    if (acts) h += '<div class="cv-acts">' + acts + '</div>';
    if (!ctx.stage) h += filesFold(it.files);
    else if (it.state === 'kept' && spec.pick && it.branch) h += filesFold(it.files, W.keptOn + it.branch);   // the stage shows the branch only here
    return h + '</div>';
  }

  function mixBox(spec, ctx) {
    var id = spec.id;
    return '<div class="cv-mix"><label class="cv-mix-l s12 t2">' + esc(W.mixLabel) +
      '<textarea class="cv-mix-t" rows="2" maxlength="' + MIX_MAX + '" data-cv-words="' + esc(id) + '" placeholder="' + esc(W.mixPh) + '" aria-label="' + esc(W.mixLabel) + '">' + esc(words[id] || '') + '</textarea></label>' +
      '<button type="button" class="btn sm cv-send" data-cv-send="' + esc(id) + '" data-cv-id="' + esc(id) + '" data-cv-url="' + esc(spec.pick_url) + '"' + (ctx.busy ? ' disabled' : '') + '>' + esc(ctx.busy ? W.sending : W.send) + '</button></div>';
  }

  // the name of the helper whose pick it is: the part's owner (opts.who), else the advice's own helper, else All-Nighter
  function whoOf(spec, opts) {
    return (opts && opts.who) || (spec.advice && spec.advice.who) || W.fallbackWho;
  }

  function html(spec, opts) {
    if (!spec || typeof spec !== 'object') return '';
    var items = list(spec.items), compact = !!(opts && opts.compact), stage = !!(opts && opts.stage);
    var ctx = { stage: stage, busy: !!busy[spec.id], advised: spec.advice && spec.advice.n != null ? Number(spec.advice.n) : null, who: whoOf(spec, opts) };
    var count = items.length;
    var h = '<div class="cv' + (compact ? ' cv-compact' : '') + (stage ? ' cv-stage' : '') + '" data-cv="' + esc(spec.id) + '">';
    if (stage) {
      if (spec.advice && spec.advice.why) h += '<div class="cv-why cv-why-top"><div class="cv-why-who">' + esc(ctx.who + W.stagePick + spec.advice.n) + '</div><div class="cv-why-text">' + esc(spec.advice.why) + '</div></div>';
    } else h += '<div class="cv-head">' + esc((count === 1 ? W.versions[0] : count + W.versions[1])) + '</div>';
    h += '<div class="cv-row">';
    if (spec.now && (spec.now.url || spec.now.label)) h += nowTile(spec.now);
    h += items.map(function (it) { return itemTile(spec, it, ctx); }).join('');
    h += '</div>';
    if (!stage && spec.advice && spec.advice.why) h += '<div class="cv-why s12 t2">' + esc(ctx.who + W.stagePick + spec.advice.n + ', “' + spec.advice.why + '”') + '</div>';
    if (spec.pick && spec.pick.n == null && spec.pick.words) h += '<div class="cv-mixed">' + esc(W.mixed + '“' + spec.pick.words + '”') + '</div>';
    if (spec.can_pick && !stage) h += mixBox(spec, ctx);
    if (errs[spec.id]) h += '<div class="cv-err s12 red" role="status">' + esc(errs[spec.id]) + '</div>';
    return h + '</div>';
  }

  // ---- the press ----
  function reasonOf(r) {
    var b = r && r.body;
    if (r && r.status === 503 && window.App && App.noConfirmLine && App.noConfirmLine()) return App.noConfirmLine();   // no person on a judge's own copy: how to get one
    return b && b.reason ? String(b.reason) : W.server + (r ? r.status : 'nothing') + '.';
  }

  function holders(root, id) {   // every drawn view of this round under root
    if (!root || !root.querySelectorAll) return [];
    var all = root.querySelectorAll('[data-cv]'), out = [];
    for (var i = 0; i < all.length; i++) if (all[i].getAttribute('data-cv') === id) out.push(all[i]);
    return out;
  }
  function paint(root, id) {   // buttons wait while a pick is on its way; a refusal shows at once
    holders(root, id).forEach(function (el) {
      var bs = el.querySelectorAll ? el.querySelectorAll('button') : [];
      for (var i = 0; i < bs.length; i++) bs[i].disabled = !!busy[id];
    });
  }

  function send(root, id, url, body) {
    if (busy[id] || !url) return;
    busy[id] = true; delete errs[id];
    paint(root, id);
    function done() { busy[id] = false; }
    App.post(url, body).then(function (r) {
      done();
      if (r.status === 200) {
        words[id] = '';
        App.redraw();
        if (window.App.talkDock && typeof window.App.talkDock.refresh === 'function') window.App.talkDock.refresh();
        heard.slice().forEach(function (f) { try { f(id); } catch (e) { /* a listener's trouble is its own */ } });
      } else {
        errs[id] = reasonOf(r);
        App.redraw();
        paint(root, id);
      }
    }, function () {
      done();
      errs[id] = W.notSent + W.unreached;
      App.redraw();
      paint(root, id);
    });
  }

  function attach(root) {
    if (!root || root.__cvAttached || !root.addEventListener) return;
    root.__cvAttached = true;
    root.addEventListener('click', function (e) {
      var t = e.target && e.target.closest ? e.target.closest('[data-cv-pick],[data-cv-send]') : null;
      if (!t || t.hasAttribute('disabled')) return;
      var id = t.getAttribute('data-cv-id'), url = t.getAttribute('data-cv-url');
      if (t.hasAttribute('data-cv-pick')) {
        var n = parseInt(t.getAttribute('data-cv-pick'), 10);
        if (n > 0) send(root, id, url, { n: n });
      } else {
        var w = String(words[id] || '').trim();
        if (w) send(root, id, url, { words: w.slice(0, MIX_MAX) });   // empty words do nothing
      }
    });
    root.addEventListener('input', function (e) {
      var t = e.target && e.target.getAttribute ? e.target : null;
      var id = t ? t.getAttribute('data-cv-words') : null;
      if (id != null) words[id] = String(t.value == null ? '' : t.value).slice(0, MIX_MAX);
    });
  }

  function onPicked(f) {   // f(round id) runs after a pick was recorded; the result takes it off again
    heard.push(f);
    return function () { heard = heard.filter(function (g) { return g !== f; }); };
  }

  // A redraw that rewrites a container's markup makes fresh <img> nodes, and a fresh one shows nothing until it is decoded again.
  // keepPics(root, redraw) runs `redraw` (which rewrites the markup under root) and puts the pictures that were already there, by
  // their address, back in place of the fresh ones, so a redraw never blanks a picture (Talk's dock redraws about once a second).
  function keepPics(root, redraw) {
    var kept = {};
    if (root && root.querySelectorAll) {
      var had = root.querySelectorAll('img.cv-img');
      for (var i = 0; i < had.length; i++) {
        var u = had[i].getAttribute('src');
        if (u) (kept[u] = kept[u] || []).push(had[i]);
      }
    }
    redraw();
    if (!root || !root.querySelectorAll) return;
    var now = root.querySelectorAll('img.cv-img');
    for (var j = 0; j < now.length; j++) {
      var n = now[j], k = n.getAttribute('src'), old = k && kept[k] && kept[k].shift();
      if (!old || old === n || !n.parentNode) continue;
      old.className = n.className;
      if (n.getAttribute('style')) old.setAttribute('style', n.getAttribute('style')); else old.removeAttribute('style');
      n.parentNode.replaceChild(old, n);
    }
  }

  App.compare = { html: html, attach: attach, onPicked: onPicked, keepPics: keepPics };
})();
