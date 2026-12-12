// The Design screen (#/design), known only while the switches `pins` and `pins_options` are both on: the product, big and
// centred, and nothing else. A click on a spot opens a small card beside it (the part there, the helper that owns it, a
// words box, "Change it" and "Show me options"); both buttons pin the spot through POST /api/pins (docs/pins.md), the
// second asks for a design round. While a helper works a numbered marker stays on the spot with one quiet line under the
// product. When the round's versions are in, the product turns into the versions side by side (App.compare with
// opts.stage), the helper's pick outlined; "Use this" posts the pick, and a box under the row starts round 2 as a pin on
// the version. Reads GET /api/pins, GET /api/design (with `owners`), GET /api/design/<round id> and the plan's drawing
// (GET /api/product/drawing) and reads again every few seconds only while something is in progress. The product and each
// version are drawn inside the Product screen's iPhone (App.productKit, frame 'phone'): the markup holds a `.dz-phone`
// holder around each picture and, after a draw, the kit's phone is rendered into it and the picture is moved into the
// phone's screen between the status bar and the home bar. Every text from the server is set through esc, never as markup.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;
  var CARD_W = 220;   // the card's width (screen-design.css)
  var CARD_EDGE = 8;   // the room kept between the card and the panel's edge
  var EVERY_MS = 4000;   // read again this often while something is in progress

  // stand-in words (picks page)
  var W = {
    crumb: 'Design',
    hint: 'Click the spot that should change.',
    none: 'There is no picture of the product yet.',
    drawnHint: 'To pin a change, press Use a picture on Product.',
    unreadable: 'The pins could not be read just now.',
    partNone: 'Not about one part',
    ownerWorks: ' works on ',
    ownersWork: ' work on ',
    noOwner: 'No agent works on this part yet',
    wordsPh: 'What should change here?',
    change: 'Change it',
    options: 'Show me options',
    close: 'Close',
    needWords: 'Write what should change.',
    notSaved: 'That did not go through: ',
    unreached: 'The server could not be reached.',
    server: 'The server answered ',
    makingN: [' is making ', ' versions'],
    makingChange: ' is making the change',
    waitingAgent: 'waiting for an agent',
    nextLabel: 'Say what to change for round 2',
    nextPh: 'For example: keep 2, but make the row taller',
    send: 'Send',
    back: 'Back to the product',
    sentTo: 'Sent to ',
    toBuild: ' to build',
    noVersionPicture: 'That version has no picture to pin on.',
    loadingVersions: 'The versions are on their way.'
  };

  var S = null;   // the shown screen's state; null when it is not shown

  function fresh() {
    return { pins: null, des: null, drawing: null, verId: '', loaded: false, bad: false, compares: {}, cmpBusy: {}, card: null, next: '', nextBusy: false,
      nextErr: '', back: null, timer: null, zoom: null, zoomRound: '', docOn: false, zoomFocus: '', refocus: null };
  }

  function list(x) { return Array.isArray(x) ? x : []; }
  function num(v) { v = Number(v); return isFinite(v) ? v : 0; }
  function round4(f) { return Math.round(f * 10000) / 10000; }
  function pct(f) { return Math.round(num(f) * 10000) / 100 + '%'; }
  function reason(r) {
    var b = r && r.body;
    if (r && r.status === 503 && App.noConfirmLine()) return App.noConfirmLine();   // no person on a judge's own copy: how to get one
    return b && b.reason ? String(b.reason) : W.server + (r ? r.status : 'nothing') + '.';
  }

  // ---- reading ----
  function readPins(m) {
    return App.get('/api/pins').then(function (a) { if (S === m) { m.pins = a; m.loaded = true; m.bad = false; } },
      function () { if (S === m && !m.loaded) m.bad = true; });   // later failures keep the last good answer
  }
  function readDesign(m) {
    return App.get('/api/design').then(function (d) { if (S === m) m.des = d; }, function () { /* the next read tries again */ });
  }
  function readDrawing(m) {
    if (!m.verId || !App.switchOn('product_drawn')) return Promise.resolve();
    var id = m.verId;
    return App.get('/api/product/drawing?version=' + encodeURIComponent(id)).then(function (a) { if (S === m && m.verId === id) m.drawing = a; },
      function () { /* the newest demo step's picture serves */ });
  }
  function readCompare(m, round) {
    var have = m.compares[round.id];
    if ((have && have.state === round.state) || m.cmpBusy[round.id]) return Promise.resolve();
    m.cmpBusy[round.id] = true;
    return App.get('/api/design/' + encodeURIComponent(round.id)).then(function (a) {
      if (S === m && a && a.compare) m.compares[round.id] = { state: round.state, spec: a.compare, round: a.round || round };
    }, function () { /* the next read tries again */ }).then(function () { m.cmpBusy[round.id] = false; });
  }

  function readAll(m) {
    return Promise.all([readPins(m), readDesign(m), readDrawing(m)]).then(function () {
      if (S !== m) return null;
      var r = stageRound();
      return r ? readCompare(m, r) : null;
    }).then(function () {
      if (S !== m) return;
      App.redraw();
      schedule(m);
    });
  }
  function schedule(m) {   // reads again only while something is in progress
    if (S !== m) return;
    if (m.timer) { clearTimeout(m.timer); m.timer = null; }
    if (!inProgress()) return;
    m.timer = setTimeout(function () { m.timer = null; if (S === m) readAll(m); }, EVERY_MS);
  }
  function kick() { if (S) readAll(S); }

  // ---- what is shown ----
  function pictures() { return list(S && S.pins && S.pins.pictures); }
  function newest(ps) {
    return ps.slice().sort(function (a, b) { return String(b.at || '') < String(a.at || '') ? -1 : String(b.at || '') > String(a.at || '') ? 1 : (a.id < b.id ? 1 : -1); })[0] || null;
  }
  function product() {   // { pic, regions, titles } of the picture the product is shown on, or null
    var ps = pictures(), d = S.drawing;
    if (d && d.shows === 'picture' && d.picture) {
      var hit = null;
      ps.forEach(function (p) { if (p.hash === d.picture.hash && p.ext === d.picture.ext && (!hit || String(p.at || '') > String(hit.at || ''))) hit = p; });
      if (hit) {
        var titles = {};
        list(d.parts).forEach(function (x) { titles[x.id] = x.title; });
        return { pic: hit, regions: list(d.regions), titles: titles };
      }
    }
    var steps = ps.filter(function (p) { return p.source === 'demo-step'; });
    var here = steps.filter(function (p) { return p.here !== false; });
    var pic = newest(here.length ? here : steps);
    return pic ? { pic: pic, regions: [], titles: {} } : null;
  }
  // With no picture, the plan's drawn layout (the Product screen's drawing, by the same product kit) is shown, with no pinning on it.
  function drawn() {
    var d = S.drawing;
    return d && d.tree && !(d.shows === 'picture' && d.picture) && typeof App !== 'undefined' && App.productKit && App.productKit.render ? d : null;
  }
  function partTitle(prod, id) {
    if (prod.titles[id]) return prod.titles[id];
    var all = list(S.pins && S.pins.parts).concat(list(prod.pic.parts));
    for (var i = 0; i < all.length; i++) if (all[i].id === id && all[i].title) return all[i].title;
    return id;
  }
  function partsAt(prod, x, y) {   // [{id, title}] for the spot: the regions that hold it, else the picture's own parts
    var seen = {}, out = [];
    prod.regions.forEach(function (r) {
      var rx = num(r.x), ry = num(r.y);
      if (x >= rx && x <= rx + num(r.w) && y >= ry && y <= ry + num(r.h) && !seen[r.part]) { seen[r.part] = 1; out.push({ id: r.part, title: partTitle(prod, r.part) }); }
    });
    if (out.length) return out;
    return list(prod.pic.parts).map(function (p) { return { id: p.id, title: p.title || partTitle(prod, p.id) }; });
  }
  function ownersOf(part) {
    var o = S.des && S.des.owners && part ? S.des.owners[part] : null;
    return list(o).map(function (x) { return x.name || x.id; });
  }
  // A hook session's name is its folder and the first 8 characters of its session id ("emma-claude 5a5a5a5a"); the id is
  // shown only when two helpers would otherwise read the same (design.py `_labels` does the same for the names it sends).
  var SESSION_ID = /^(.*\S) [0-9a-f]{8}$/;
  function bareName(name) { var m = SESSION_ID.exec(name); return m ? m[1] : name; }
  function helperName(id) {
    var hs = list(S.pins && S.pins.helpers);
    for (var i = 0; i < hs.length; i++) if (hs[i].id === id) {
      var name = hs[i].name || id, bare = bareName(name);
      var same = hs.filter(function (o) { return bareName(o.name || o.id) === bare; });
      return same.length > 1 ? name : bare;
    }
    return '';
  }

  // the round the screen follows: the newest round pinned on the product's picture, then every round pinned on a version of it
  function chain() {
    var prod = product();
    if (!prod || !S.des) return null;
    var rounds = list(S.des.rounds);   // newest first
    var root = null;
    for (var i = 0; i < rounds.length; i++) if (rounds[i].pin && rounds[i].pin.picture === prod.pic.id) { root = rounds[i]; break; }
    if (!root) return null;
    var vers = {}, cur = root;
    function take(r) { list(r.versions).forEach(function (v) { vers[v.id] = 1; }); }
    take(root);
    rounds.slice().reverse().forEach(function (r) {
      if (r.id !== root.id && r.after && vers[r.after]) { cur = r; take(r); }
    });
    return { root: root, cur: cur };
  }
  function stageRound() {   // the round whose versions are shown now, or null
    var c = chain();
    return c && (c.cur.state === 'ready' || c.cur.state === 'picked') && S.back !== c.cur.id ? c.cur : null;
  }
  // the picture on show: the product's, but while a round that follows a version waits, that version's picture the round was pinned on
  function shown() {
    var prod = product(), c = chain();
    if (!prod || !c || c.cur === c.root || !(c.cur.state === 'waiting' || c.cur.state === 'unowned')) return prod;
    var id = c.cur.pin && c.cur.pin.picture, hit = null;
    pictures().forEach(function (p) { if (p.id === id) hit = p; });
    return hit ? { pic: hit, regions: [], titles: {}, version: true } : prod;
  }
  function lineFor(pin, round) {
    if (round) {
      var who = round.owner && (round.owner.name || round.owner.id);
      return who ? who + W.makingN[0] + (round.count || 4) + W.makingN[1] : W.waitingAgent;
    }
    var name = '';
    list(pin && pin.to).forEach(function (id) { if (!name) name = helperName(id); });
    return name ? name + W.makingChange : W.waitingAgent;
  }
  function markers() {
    var prod = shown(), out = [];
    if (!prod || !S.pins) return out;
    var byPin = {};
    list(S.des && S.des.rounds).forEach(function (r) { if (r.pin) byPin[r.pin.id] = r; });
    list(S.pins.pins).forEach(function (p) {
      if (p.picture !== prod.pic.id || p.state === 'done' || p.state === 'wont') return;
      var r = byPin[p.id];
      if (r && (r.state === 'ready' || r.state === 'picked')) return;
      out.push({ n: p.n, x: num(p.x), y: num(p.y), line: lineFor(p, r) });
    });
    var c = chain();
    if (c && !prod.version && c.cur !== c.root && (c.cur.state === 'waiting' || c.cur.state === 'unowned')) {   // the version's picture is not here yet: the marker stays on the product's
      out.push({ n: c.root.pin.n, x: num(c.root.pin.x), y: num(c.root.pin.y), line: lineFor(null, c.cur) });
    }
    return out;
  }
  function inProgress() {
    if (!S || !S.loaded) return false;
    var r = stageRound();
    return markers().length > 0 || !!(r && !S.compares[r.id]);
  }

  // ---- drawing ----
  function imgTag(pic, cls) {
    var src = App.pins && App.pins.url ? App.pins.url(pic) : '';
    return src ? '<img class="' + cls + '" alt="" draggable="false" src="' + esc(src) + '">' : '';
  }

  function cardHtml(prod) {
    var c = S.card, h = '';
    var left = c.side === 'left';
    var pos = 'top:' + pct(c.y) + ';transform:' + (c.shift ? 'translate(' + c.shift + 'px,-' + pct(c.y) + ')' : 'translateY(-' + pct(c.y) + ')');
    var link = left ? 'left:calc(2px - var(--dz-gl,14px));width:calc(' + pct(c.x) + ' + var(--dz-gl,14px) - 11px)' :
      'left:calc(' + pct(c.x) + ' + 9px);width:calc(100% - ' + pct(c.x) + ' + var(--dz-gr,14px) - 11px)';
    h += '<span class="dz-link" style="top:' + pct(c.y) + ';' + link + '"></span>';
    var cands = partsAt(prod, c.x, c.y);
    var cur = c.part;
    var title = '';
    for (var i = 0; i < cands.length; i++) if (cands[i].id === cur) title = cands[i].title;
    h += '<div class="dz-card ' + (left ? 'dz-card-l' : 'dz-card-r') + '" style="' + pos + '" role="dialog">';
    h += '<button type="button" class="dz-x" data-dz="close" aria-label="' + esc(W.close) + '">×</button>';
    if (cands.length > 1) {
      h += '<select class="dz-part" data-dz-field="part" aria-label="' + esc(title) + '">' + cands.map(function (p) {
        return '<option value="' + esc(p.id) + '"' + (p.id === cur ? ' selected' : '') + '>' + esc(p.title) + '</option>';
      }).join('') + '</select>';
    } else if (cands.length) h += '<div class="dz-part-name">' + esc(cands[0].title) + '</div>';
    var names = ownersOf(cur);
    h += '<div class="dz-owner s12 t2">' + esc(names.length ? names.join(', ') + (names.length > 1 ? W.ownersWork : W.ownerWorks) + title : W.noOwner) + '</div>';
    if (c.sent) {
      h += '<div class="dz-err s12" role="status">' + esc(c.err) + '</div>';
      return h + '</div>';
    }
    h += '<textarea class="dz-words" data-dz-field="words" rows="3" maxlength="500" placeholder="' + esc(W.wordsPh) + '" aria-label="' + esc(W.wordsPh) + '"' + (c.busy ? ' disabled' : '') + '></textarea>';
    if (c.err) h += '<div class="dz-err s12" role="status">' + esc(c.err) + '</div>';
    else if (App.noConfirmLine()) h += '<div class="dz-err s12 dz-noperson" role="status">' + esc(App.noConfirmLine()) + '</div>';
    h += '<div class="dz-btns"><button type="button" class="btn sm dz-change" data-dz="change"' + (c.busy ? ' disabled' : '') + '>' + esc(W.change) + '</button>' +
      '<button type="button" class="btn sm pri dz-options" data-dz="options"' + (c.busy ? ' disabled' : '') + '>' + esc(W.options) + '</button></div>';
    return h + '</div>';
  }

  function pointingHtml(prod) {
    var pic = prod.pic, w = num(pic.width), hgt = num(pic.height);
    var lines = markers().map(function (m) { return m.line; });
    var h = lines.length ? '<div class="dz-hint dz-hint-work" role="status">' + lines.map(esc).join('<br>') + '</div>' : '<div class="dz-hint">' + esc(W.hint) + '</div>';
    h += '<div class="dz-box"><div class="dz-phone dz-ph-base" data-dz-phone' + (w && hgt ? ' style="--r:' + round4(w / hgt) + '"' : '') + '>';
    h += '<div class="dz-pic" data-dz-pic="' + esc(pic.id) + '">' + imgTag(pic, 'dz-img') + '<div class="dz-marks">';
    markers().forEach(function (m) {
      h += '<span class="dz-marker" style="left:' + pct(m.x) + ';top:' + pct(m.y) + '"><span class="dz-n">' + esc(m.n) + '</span></span>';
    });
    if (S.card) h += '<span class="dz-spot" style="left:' + pct(S.card.x) + ';top:' + pct(S.card.y) + '"></span>';
    h += '</div></div></div>';
    if (S.card) h += '<div class="dz-anchor">' + cardHtml(prod) + '</div>';
    h += '</div>';
    return h;
  }

  // each version's picture, and the small "now" one, gets a phone holder (compare-view.js draws only the flat frame); the tile's label, badge and button stay as drawn
  var ITEM_FRAME = /(<div class="cv-tile cv-(?:item|now)[^>]*>(?:<span class="cv-badge">[^<]*<\/span>)?<div class="cv-frame">)(<img[^>]*>|<div class="cv-nopic[^>]*>[^<]*<\/div>)(<\/div>)/g;
  function inPhones(h) {
    return h.replace(ITEM_FRAME, function (m, a, b, c) { return a + '<div class="dz-phone dz-ph-ver" data-dz-phone>' + b + '</div>' + c; });
  }

  function stageHtml(round) {
    var have = S.compares[round.id];
    if (!have) return '<div class="dz-stage"><div class="dz-working s13 t2">' + esc(W.loadingVersions) + '</div></div>';
    var who = round.owner && (round.owner.name || round.owner.id) || '';
    var h = '<div class="dz-stage">' + inPhones(App.compare.html(have.spec, { stage: true, who: who }));
    if (round.state === 'picked' && have.spec.pick && who) h += '<div class="dz-sent s13 t2" role="status">' + esc(W.sentTo + who + W.toBuild) + '</div>';
    h += '<div class="dz-next"><label class="dz-next-l s12 t2">' + esc(W.nextLabel) +
      '<textarea class="dz-next-t" data-dz-field="next" rows="2" maxlength="500" placeholder="' + esc(W.nextPh) + '" aria-label="' + esc(W.nextLabel) + '"' + (S.nextBusy ? ' disabled' : '') + '></textarea></label>' +
      '<button type="button" class="btn sm" data-dz="next"' + (S.nextBusy ? ' disabled' : '') + '>' + esc(W.send) + '</button></div>';
    if (S.nextErr) h += '<div class="dz-err s12" role="status">' + esc(S.nextErr) + '</div>';
    h += '<span class="dz-back" data-dz="back" role="link" tabindex="0">' + esc(W.back) + '</span></div>';
    return h;
  }

  // ---- the large view of one version (design-zoom.js): S.zoom is the shown version's number, kept across redraws ----
  function zoomItems() {   // the items of the stage's round, or [] when there is no stage; the large view is cleared with the stage it opened over
    var round = stageRound(), have = round && S.compares[round.id];
    if (S.zoom != null && (!have || S.zoomRound !== round.id || App.designZoom.indexOf(have.spec, S.zoom) < 0)) S.zoom = null;
    return have ? list(have.spec.items) : [];
  }
  function zoomHtml(round) {
    zoomItems();   // clears the large view when its round is gone
    if (S.zoom == null || !App.designZoom) return '';
    var who = round.owner && (round.owner.name || round.owner.id) || '';
    return App.designZoom.html(S.compares[round.id].spec, S.zoom, { who: who });
  }
  function zoom(n) {   // open version n large (null closes it)
    if (!S) return;
    if (n == null) { closeZoom(); return; }
    var round = stageRound(), have = round && S.compares[round.id];
    if (!have || !App.designZoom || App.designZoom.indexOf(have.spec, n) < 0) return;
    S.zoom = Number(n); S.zoomRound = round.id;
    if (!S.zoomFocus) S.zoomFocus = '[data-dz="zoom-close"]';
    App.redraw();
  }
  function closeZoom() {
    if (!S || S.zoom == null) return;
    S.refocus = S.zoom; S.zoom = null; S.zoomFocus = '';
    App.redraw();
  }
  function stepZoom(d, focus) {   // the next (d = 1) or previous (d = -1) version, round the ends
    var items = zoomItems();
    if (S.zoom == null || !items.length) return;
    var i = App.designZoom.indexOf(S.compares[S.zoomRound].spec, S.zoom);
    S.zoom = Number(items[(i + d + items.length) % items.length].n);
    S.zoomFocus = focus || '[data-dz="zoom-close"]';
    App.redraw();
  }

  function html() {
    zoomItems();   // the large view goes with the stage it opened over
    var h = '<div class="dz-wrap"><div class="dz-main">';
    if (!S.loaded) return h + (S.bad ? '<div class="dz-working s13 t2">' + esc(W.unreadable) + '</div>' : '') + '</div></div>';
    var round = stageRound();
    if (round && S.compares[round.id]) return h + stageHtml(round) + '</div></div>' + zoomHtml(round);
    var prod = shown();
    if (prod) h += pointingHtml(prod);
    else if (drawn()) h += '<div class="dz-box"><div class="dz-drawn" data-dz-drawn></div></div><div class="dz-working s13 t2">' + esc(W.drawnHint) + '</div>';
    else h += '<div class="dz-working s13 t2">' + esc(W.none) + '</div>';
    return h + '</div></div>';
  }

  // ---- doing ----
  function onPoint(x, y) {   // a click on the product, as fractions of its picture
    if (!S || !S.loaded || stageRound() && S.compares[stageRound().id]) return;
    var prod = shown();
    if (!prod) return;
    x = round4(Math.max(0, Math.min(1, num(x)))); y = round4(Math.max(0, Math.min(1, num(y))));
    var cands = partsAt(prod, x, y);
    S.card = { x: x, y: y, part: cands.length ? cands[0].id : '', words: S.card ? S.card.words : '', busy: false, err: '', sent: false, side: S.card ? S.card.side : 'right' };
    App.redraw();
  }

  function postPin(body, pic, marks) {
    return Promise.resolve().then(function () { return App.pins && App.pins.drawCopy ? App.pins.drawCopy(pic, marks) : null; }).then(function (blob) {
      return blob ? App.pins.upload(blob).then(function (i) { return i.hash; }) : null;
    }).catch(function () { return null; }).then(function (hash) {   // a drawn copy that fails never stops the pin
      if (hash) body.drawn = hash;
      return App.post('/api/pins', body);
    });
  }

  function send(options) {
    var m = S, c = m && m.card, prod = m && shown();
    if (!c || c.busy || c.sent || !prod) return;
    var words = String(c.words || '').trim();
    if (!words) { c.err = W.needWords; App.redraw(); return; }
    var pic = prod.pic;
    var body = { picture: pic.id, x: c.x, y: c.y, w: 0, h: 0, words: words, parts: c.part ? [c.part] : [], options: !!options };
    var marks = list(m.pins && m.pins.pins).filter(function (p) { return p.picture === pic.id; }).map(function (p) {
      return { id: p.id, n: p.n, x: num(p.x), y: num(p.y), w: num(p.w), h: num(p.h), words: p.words, state: p.state };
    });
    var n = marks.reduce(function (a, p) { return Math.max(a, Number(p.n) || 0); }, 0) + 1;
    marks.push({ id: 'new', n: n, x: c.x, y: c.y, w: 0, h: 0, words: words, state: 'open' });
    c.busy = true; c.err = '';
    App.redraw();
    postPin(body, pic, marks).then(function (r) {
      if (S !== m) return;
      c.busy = false;
      if (r.status === 200) {
        if (r.body && r.body.round_error) { c.sent = true; c.err = String(r.body.round_error); }   // the pin stands, the round was not started
        else m.card = null;
        if (r.body && r.body.round && !r.body.round_error) m.back = null;   // a new round takes the stage; no round leaves the old one where it was
        kick();
        return;
      }
      c.err = W.notSaved + reason(r);
      App.redraw();
    }, function () { if (S === m) { c.busy = false; c.err = W.notSaved + W.unreached; App.redraw(); } });
  }

  function sendNext() {
    var m = S, round = stageRound(), have = round && m.compares[round.id];
    if (!m || !have || m.nextBusy) return;
    var words = String(m.next || '').trim();
    if (!words) { m.nextErr = W.needWords; App.redraw(); return; }
    var items = list(have.spec.items), want = round.pick && round.pick.n != null ? round.pick.n : (round.advice ? round.advice.n : null);
    var item = null;
    items.forEach(function (it) { if (it.n === want) item = it; });
    item = item || items[0];
    var ver = null;
    list(round.versions).forEach(function (v) { if (item && v.n === item.n) ver = v; });
    if (!item || !item.picture) { m.nextErr = W.noVersionPicture; App.redraw(); return; }
    var root = chain().root.pin;
    var body = { picture: item.picture, x: num(root.x), y: num(root.y), w: 0, h: 0, words: words, parts: list(round.parts).map(function (p) { return p.id; }), options: true };
    var marks = [{ id: 'new', n: 1, x: body.x, y: body.y, w: 0, h: 0, words: words, state: 'open' }];
    m.nextBusy = true; m.nextErr = '';
    App.redraw();
    postPin(body, ver && ver.picture, marks).then(function (r) {
      if (S !== m) return;
      m.nextBusy = false;
      if (r.status === 200) {
        m.next = '';
        var box = scr && scr.querySelector ? scr.querySelector('textarea.dz-next-t') : null;
        if (box) box.value = '';   // the box on the page still holds the sent words, and a redraw copies them back (typed)
        if (r.body && r.body.round_error) m.nextErr = String(r.body.round_error);
        else if (r.body && r.body.round) m.back = null;
        kick();
        return;
      }
      m.nextErr = W.notSaved + reason(r);
      App.redraw();
    }, function () { if (S === m) { m.nextBusy = false; m.nextErr = W.notSaved + W.unreached; App.redraw(); } });
  }

  function goBack() { var r = stageRound(); S.back = r ? r.id : null; S.card = null; App.redraw(); }

  // ---- events ----
  function onClick(e) {
    if (!S || !e.target || !e.target.closest) return;
    var t = e.target.closest('[data-dz]');
    if (t) {
      var what = t.getAttribute('data-dz');
      if (t.hasAttribute('disabled')) return;
      if (what === 'zoom-close') { if (!(S.openedAt && Date.now() - S.openedAt < 300)) closeZoom(); return; }
      if (what === 'zoom-prev') { stepZoom(-1, '[data-dz="zoom-prev"]'); return; }
      if (what === 'zoom-next') { stepZoom(1, '[data-dz="zoom-next"]'); return; }
      if (what === 'change') send(false);
      else if (what === 'options') send(true);
      else if (what === 'close') { S.card = null; App.redraw(); }
      else if (what === 'next') sendNext();
      else if (what === 'back') goBack();
      return;
    }
    if (e.target.closest('.dz-card')) return;
    var tile = e.target.closest('.cv-item');   // the stage's tile, anywhere but its buttons, links and folds, opens the large view
    if (tile && !e.target.closest('button,a,summary,details,textarea,input') && !e.target.closest('.dz-zoom')) { zoom(tile.getAttribute('data-cv-n')); return; }
    var pic = e.target.closest('.dz-pic');
    if (!pic || !pic.getBoundingClientRect) return;
    var rect = pic.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    onPoint((e.clientX - rect.left) / rect.width, (e.clientY - rect.top) / rect.height);
  }
  function onInput(e) {
    var t = e.target && e.target.getAttribute ? e.target : null;
    var f = t ? t.getAttribute('data-dz-field') : null;
    if (!S || !f) return;
    var v = String(t.value == null ? '' : t.value);
    if (f === 'words' && S.card) S.card.words = v.slice(0, 500);
    else if (f === 'next') S.next = v.slice(0, 500);
    else if (f === 'part' && S.card) { S.card.part = v; App.redraw(); }
  }
  function onKey(e) {
    if (S && S.zoom != null && App.designZoom) {
      var tag = e.target && e.target.tagName ? String(e.target.tagName).toUpperCase() : '';
      var typing = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || tag === 'IFRAME' || !!(e.target && e.target.isContentEditable);
      if (e.key === 'Escape') { if (e.preventDefault) e.preventDefault(); closeZoom(); return; }
      if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && !typing && !e.ctrlKey && !e.metaKey && !e.altKey) {
        if (e.preventDefault) e.preventDefault();
        stepZoom(e.key === 'ArrowRight' ? 1 : -1, activeZoomKey());
        return;
      }
      if (e.key === 'Tab') {
        var root = scr && scr.querySelector ? scr.querySelector('.dz-zoom') : null;
        App.designZoom.trapTab(e, root, typeof document !== 'undefined' ? document.activeElement : null);
        return;
      }
    } else if (S && (e.key === 'Enter' || e.key === ' ') && e.target && e.target.matches && e.target.matches('.cv-item') && !(e.target.closest && e.target.closest('.dz-zoom'))) {
      if (e.preventDefault) e.preventDefault();
      zoom(e.target.getAttribute('data-cv-n'));
      S.openedAt = Date.now();   // a Space key's release must not press the button focus has just moved to
      return;
    }
    if (S && (e.key === 'Enter' || e.key === ' ') && e.target && e.target.closest && e.target.closest('[data-dz="back"]')) {
      if (e.preventDefault) e.preventDefault();
      goBack();
      return;
    }
    if (S && S.card && e.key === 'Escape' && e.target && e.target.closest && e.target.closest('.dz-card')) { S.card = null; App.redraw(); }
  }

  function typed(el) {   // the words in the boxes as the person typed them, so a redraw keeps them
    var q = el.querySelector ? el.querySelector('textarea.dz-words') : null;
    if (q && S.card && typeof q.value === 'string') S.card.words = q.value;
    var n = el.querySelector ? el.querySelector('textarea.dz-next-t') : null;
    if (n && typeof n.value === 'string') S.next = n.value;
  }
  function restore(el, focus) {   // a redrawn box gets its words back
    var q = el.querySelector ? el.querySelector('textarea.dz-words') : null;
    if (q && S.card) { q.value = S.card.words || ''; if (focus === 'words' && q.focus) q.focus(); }
    var n = el.querySelector ? el.querySelector('textarea.dz-next-t') : null;
    if (n) { n.value = S.next || ''; if (focus === 'next' && n.focus) n.focus(); }
  }
  function activeZoomKey() {   // a selector for the large view's focused button, so a redraw puts focus back on it
    var a = typeof document !== 'undefined' ? document.activeElement : null;
    if (!a || !a.closest || !a.getAttribute || !a.closest('.dz-zoom')) return '';
    var k = a.getAttribute('data-dz');
    return k ? '[data-dz="' + k + '"]' : a.hasAttribute('data-cv-pick') ? '[data-cv-pick]' : '';
  }
  function zoomFocus(el, want, again) {   // focus in the large view: on the button asked for, else back on "Back to all versions"; the view itself when no button took it
    var root = el.querySelector ? el.querySelector('.dz-zoom') : null;
    if (!root) return;
    var b = want ? root.querySelector('button' + want) : null;   // buttons only: the backdrop carries data-dz="zoom-close" too and cannot take focus
    if (!b || b.disabled) b = root.querySelector('button[data-dz="zoom-close"]');
    if (b && b.focus) b.focus();
    var a = typeof document !== 'undefined' ? document.activeElement : null;
    if (a && root.contains && !root.contains(a) && root.focus) root.focus();   // the page kept focus on the body or the old tile: the view takes it, so the keys reach it
    // A real browser settles focus after the click that opened the view has finished; once more a frame later, if focus is still outside.
    if (!again && typeof window !== 'undefined' && window.requestAnimationFrame) {
      window.requestAnimationFrame(function () {
        var now = typeof document !== 'undefined' ? document.activeElement : null;
        if (S && scr === el && S.zoom != null && now && root.contains && !root.contains(now)) zoomFocus(el, '[data-dz="zoom-close"]', true);
      });
    }
  }
  // While the view is open the keys are also heard on the document: a click on the picture or the side text leaves focus on the page's body, outside the screen.
  function onDocKey(e) {
    if (!S || S.zoom == null || !e || e.defaultPrevented) return;
    var t = e.target, root = scr && scr.querySelector ? scr.querySelector('.dz-zoom') : null;
    if (t && t.nodeType && root && root.contains && root.contains(t)) return;   // the screen's own listener has had it
    if (t && t.nodeType && scr && scr.contains && scr.contains(t)) return;
    if (t && t.tagName && !/^(BODY|HTML)$/i.test(String(t.tagName)) && t.nodeType) return;   // a box elsewhere on the page keeps its keys
    onKey(e);
  }
  function syncDocKey() {
    if (typeof document === 'undefined' || !document.addEventListener) return;
    var want = !!(S && S.zoom != null);
    if (want && !S.docOn) { document.addEventListener('keydown', onDocKey); S.docOn = true; }
    else if (!want && S && S.docOn) { document.removeEventListener('keydown', onDocKey); S.docOn = false; }
  }
  function focused() {
    var a = typeof document !== 'undefined' ? document.activeElement : null;
    if (!a || !a.classList) return '';
    return a.classList.contains('dz-words') ? 'words' : a.classList.contains('dz-next-t') ? 'next' : '';
  }

  // The card goes right of the product when it fits inside the panel's box (not the window: the Talk dock may take the
  // right side), else left, else on the side with more room, moved in by `shift` pixels so it stays inside the panel.
  function placeCard(el) {
    if (!S || !S.card || !el.querySelector) return;
    var box = el.querySelector('.pk-device') || el.querySelector('.dz-box');
    if (!box || !box.getBoundingClientRect || !el.getBoundingClientRect) return;
    var b = box.getBoundingClientRect(), w = el.getBoundingClientRect();
    var need = CARD_W + 14 + CARD_EDGE, room = w.right - b.right, roomL = b.left - w.left;
    var side = room >= need ? 'right' : roomL >= need ? 'left' : room >= roomL ? 'right' : 'left';
    var shift = side === 'right' ? Math.min(0, room - need) : Math.max(0, need - roomL);
    shift = room >= need || roomL >= need ? 0 : Math.round(shift);
    if (side !== S.card.side || shift !== (S.card.shift || 0)) { S.card.side = side; S.card.shift = shift; App.redraw(); }
  }

  // The phone: the product kit draws the iPhone into each holder in the markup and the holder's picture moves into its screen,
  // in a box that leaves the status bar above and the home bar below (the same insets as product-live.js: 54 and 21).
  // A holder that already has its phone is left alone, so a redraw with the same markup never stacks a second one.
  // Each kit handle is kept with its holder: a redraw lets go of the handles whose holder is gone, and unmount of all of them.
  var kits = [];
  function letGo(el) {   // el: the panel, to keep the handles whose holder is still inside it; none: let all go
    kits = kits.filter(function (e) {
      if (el && el.contains && el.contains(e.h)) return true;
      if (e.k && typeof e.k.destroy === 'function') e.k.destroy();
      return false;
    });
  }
  function phones(el) {
    var kit = typeof App !== 'undefined' ? App.productKit : null;
    if (!kit || !kit.render || !el.querySelectorAll || typeof document === 'undefined') return;
    letGo(el);
    var hs = el.querySelectorAll('[data-dz-phone]');
    for (var i = 0; i < hs.length; i++) {
      var h = hs[i];
      if (h.querySelector('.pk-root')) continue;
      var kids = Array.prototype.slice.call(h.childNodes);
      var k = kit.render(h, { frame: 'phone', tree: null, parts: [], selected: null, tags: false });
      var inner = document.createElement('div');
      inner.className = 'dz-ph-in';
      kids.forEach(function (c) { inner.appendChild(c); });
      if (k && k._screen) k._screen.appendChild(inner);
      if (k) kits.push({ h: h, k: k });
    }
    var dh = el.querySelector('[data-dz-drawn]'), d = S && drawn();
    if (dh && d && !dh.querySelector('.pk-root')) {
      var parts = list(d.parts).filter(function (p) { return !(p.parent && (p.state === 'being-drawn' || p.state === 'not-placed')); })
        .map(function (p) { return { id: p.id, title: String(p.title || p.id), state: p.state || 'live' }; });
      var dk = kit.render(dh, { frame: d.frame, tree: d.tree, parts: parts, selected: null, tags: true });
      if (dk) kits.push({ h: dh, k: dk });
    }
  }
  // A redraw rebuilds the markup, and a fresh <img> shows nothing until it is fetched again: the pictures already on the screen
  // are kept (by their address) and put back in place of the fresh ones, so a redraw never blanks a phone.
  var PICS = 'img.dz-img,img.cv-img,img.dz-zoom-img';
  function picKey(n) {   // the picture's address, apart for the large view's picture, which shares it with the tile's
    var u = n.getAttribute('src');
    return u && n.classList && n.classList.contains('dz-zoom-img') ? 'zoom|' + u : u;
  }
  function savePics(el) {
    var out = {};
    if (!el.querySelectorAll) return out;
    var all = el.querySelectorAll(PICS);
    for (var i = 0; i < all.length; i++) { var u = picKey(all[i]); if (u && !out[u]) out[u] = all[i]; }
    return out;
  }
  function putPics(el, kept) {
    if (!el.querySelectorAll) return;
    var all = el.querySelectorAll(PICS);
    for (var i = 0; i < all.length; i++) {
      var n = all[i], u = picKey(n), old = u && kept[u];
      if (!old || old === n || !n.parentNode) continue;
      old.className = n.className;
      if (n.getAttribute('style')) old.setAttribute('style', n.getAttribute('style')); else old.removeAttribute('style');
      n.parentNode.replaceChild(old, n);
      delete kept[u];
    }
  }
  // The card and its line lie over the picture's exact box (the anchor), pushed out past the phone's edge by the room the bezel takes.
  function placeAnchor(el) {
    if (!el.querySelector) return;
    var a = el.querySelector('.dz-anchor'), pic = el.querySelector('.dz-pic'), box = el.querySelector('.dz-box'), dev = el.querySelector('.pk-device');
    if (!a || !pic || !box || !pic.getBoundingClientRect) return;
    var p = pic.getBoundingClientRect(), b = box.getBoundingClientRect(), d = dev ? dev.getBoundingClientRect() : p;
    a.style.left = Math.round(p.left - b.left) + 'px';
    a.style.top = Math.round(p.top - b.top) + 'px';
    a.style.width = Math.round(p.width) + 'px';
    a.style.height = Math.round(p.height) + 'px';
    a.style.setProperty('--dz-gr', Math.round(14 + Math.max(0, d.right - p.right)) + 'px');
    a.style.setProperty('--dz-gl', Math.round(14 + Math.max(0, p.left - d.left)) + 'px');
  }

  var off = null, ro = null, raf = 0, scr = null;
  var def = {
    built: true, nav: 'design',
    topbar: function () { return '<div class="crumb"><span>' + esc(W.crumb) + '</span></div><span class="grow"></span>'; },
    mount: function (el, ctx) {
      S = fresh();
      scr = el;
      S.verId = ctx && ctx.ver ? ctx.ver.id : '';
      el.addEventListener('click', onClick);
      el.addEventListener('input', onInput);
      el.addEventListener('change', onInput);
      el.addEventListener('keydown', onKey);
      off = App.compare.onPicked(function () { closeZoom(); kick(); });
      if (typeof window !== 'undefined' && typeof window.ResizeObserver === 'function' && window.requestAnimationFrame) {
        // The kit's own observer rescales the phone in a frame it asks for when its holder changes, and it may be called after this
        // one; the anchor is placed one frame after that frame, so it always measures the picture where the phone has settled.
        ro = new window.ResizeObserver(function () {
          if (raf) return;
          raf = window.requestAnimationFrame(function () {
            raf = window.requestAnimationFrame(function () { raf = 0; if (S) { placeAnchor(el); placeCard(el); } });
          });
        });
        ro.observe(el);
      }
      readAll(S);
    },
    draw: function (el, ctx) {
      if (!S) return;
      var ver = ctx && ctx.ver ? ctx.ver.id : '';
      if (ver !== S.verId) { S.verId = ver; readDrawing(S).then(function () { App.redraw(); }); }
      App.compare.attach(el);
      typed(el);
      var h = html(), changed = el._html !== h, f = changed ? focused() : '', kept = changed ? savePics(el) : null;
      var zk = changed ? activeZoomKey() : '';
      U.setHtml(el, h);
      if (changed) { phones(el); putPics(el, kept); restore(el, f); }
      syncDocKey();
      if (S.zoom != null && (changed || S.zoomFocus)) { zoomFocus(el, S.zoomFocus || zk); S.zoomFocus = ''; }
      else if (S.zoom == null && S.refocus != null) {   // closed: focus goes back to the tile of the version last shown
        var tl = el.querySelector ? el.querySelector('.cv-item[data-cv-n="' + S.refocus + '"]') : null;
        if (tl && tl.focus) tl.focus();
        S.refocus = null;
      }
      placeAnchor(el);
      placeCard(el);
    },
    unmount: function (el) {
      if (el && el.removeEventListener) {
        el.removeEventListener('click', onClick); el.removeEventListener('input', onInput);
        el.removeEventListener('change', onInput); el.removeEventListener('keydown', onKey);
      }
      if (S && S.docOn && typeof document !== 'undefined') document.removeEventListener('keydown', onDocKey);
      if (S && S.timer) clearTimeout(S.timer);
      if (off) off();
      off = null; S = null; scr = null;
      if (ro) ro.disconnect();
      if (raf && window.cancelAnimationFrame) window.cancelAnimationFrame(raf);
      ro = null; raf = 0;
      letGo();
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    onPoint: onPoint,
    zoom: zoom,
    placeCard: placeCard
  };
  App.screen('design', def);
})();
