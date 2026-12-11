// The product drawn (docs/product-drawing.md): the Product screen's 50/50 split, shown only while the switch `product_drawn` is on.
// The text is on the left: the main view (`#/product`) has the name, the product sentence (what it is and who it is for), the
// version and a link "Product requirements"; the requirements view (`#/product/requirements`) has every part with what it does and
// who builds it, what sits underneath and what was dropped and why. The drawing of the product is on the right in both: the
// assistant's drawing in a hand-made frame (product-kit.js), or a teammate's picture with each part boxed on it. Selecting a row lights its
// spot on the drawing and pressing a spot selects its row, in the requirements view (the selected part is the address
// `#/product/<part id>`, which shows the requirements view with that part selected, as the
// ordinary Product screen takes it for a selected row). Every text is set with textContent, never as markup. `draw` answers false when it cannot draw
// (screen-product.js then draws as it always does). A classic script that registers with window.App; class names start with pd-.
(function () {
  'use strict';

  var U = window.App.util;
  var NS_MARK = '\u0000product-drawn';   // what the container's html cache holds, so no other screen's html ever matches it
  var NOTICE_MS = 5000;        // the reason nothing could be recorded shows this long after a person tried (stand-in time, picks page)
  var POLL_MS = 3000;          // the drawing is read again this often while the assistant is drawing
  var POLL_SLOW_MS = 8000;     // and this often otherwise
  var ALIVE_MS = 2500;         // the frame draws once a second while the screen is shown; no draw for this long means it was left

  // stand-in words (picks page)
  var W = {
    inIt: 'IN IT',
    noOne: 'No one yet',
    under: 'Underneath',
    dropped: 'Dropped',
    req: 'Product requirements',
    back: 'Back to Product',
    why: 'Why',
    noGround: 'no one yet',
    beingDrawn: 'being drawn',
    notPlaced: 'not placed yet',
    notPlacedHead: 'Not placed yet',
    waiting: 'Reading the drawing.',
    unread: 'The drawing could not be read just now.',
    usePicture: 'Use a picture',
    askPicture: 'Paste a picture (Cmd+V), drop one here, or',
    choose: 'choose a file',
    cancel: 'Cancel',
    saving: 'Saving the picture.',
    box: 'Box ',
    boxHelp: 'Drag a box round it on the picture.',
    clickNotBox: 'Drag a box round it; a single click is not a box.',
    skip: 'Skip',
    done: 'Done',
    save: 'Save the boxes',
    frame: 'Frame',
    pictureFrom: 'Picture from ',
    handed: 'Handed to '
  };
  var GROUNDWORK = /^groundwork$/i;   // the part that holds the project's setup sits under the rest, not among them, and has no spot on the drawing (its title is the only mark the plan gives it; the same rule as productdrawing.is_underneath)

  var REQUIREMENTS = 'requirements';

  var S = null;   // the one screen's state, made on the first draw and kept while the screen is shown

  function enc(id) { return encodeURIComponent(id); }
  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }
  function now() { return Date.now(); }

  // ---- small DOM helpers: text only ----
  function el(tag, cls, text, parent) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null && text !== '') e.textContent = String(text);
    if (parent) parent.appendChild(e);
    return e;
  }
  function attr(e, k, v) { e.setAttribute(k, v); return e; }
  function clear(e) { while (e.firstChild) e.removeChild(e.firstChild); }
  function pct(f) { return Math.round(Number(f) * 10000) / 100 + '%'; }
  function has(list, x) { return list.indexOf(x) >= 0; }

  // ---- what each part is called, who builds it, what is said of it: the same reads Product's rows use ----
  function helperList(ctx) { return (ctx.helpers && ctx.helpers.helpers) || []; }
  function partNames(graph, ver) {
    var names = {};
    (ver.part_notes || []).forEach(function (n) { if (n.name) names[n.part] = n.name; });
    (ver.drop_reasons || []).forEach(function (n) { if (n.name) names[n.part] = n.name; });
    (graph.items || []).forEach(function (it) { if (it.kind === 'Choice' && it.name) names[it.id] = it.name; });
    return names;
  }
  // { partId: [{helper, work}] }, earliest work first (Product's servingOf)
  function servingOf(ctx) {
    var serving = {};
    helperList(ctx).forEach(function (h) {
      if (U.endedFor(h, ctx.ver)) return;
      (h.works || []).forEach(function (w) {
        (w.choices || []).forEach(function (c) { (serving[c.id] = serving[c.id] || []).push({ helper: h, work: w }); });
      });
    });
    Object.keys(serving).forEach(function (id) {
      serving[id].sort(function (a, b) {
        var x = ms(a.work.at), y = ms(b.work.at);
        if (x == null) x = Infinity;
        if (y == null) y = Infinity;
        return x !== y ? x - y : String(a.helper.name).localeCompare(String(b.helper.name), undefined, { numeric: true });
      });
    });
    return serving;
  }
  function helpersOn(serving, id) {   // one entry per helper whose work serves the part
    var seen = {}, out = [];
    (serving[id] || []).forEach(function (s) {
      if (seen[s.helper.id]) return;
      seen[s.helper.id] = 1;
      out.push(s.helper);
    });
    return out;
  }
  function handedTo(partId) {   // who a tap on Talk's "Who takes <part>?" handed the part to, until that helper's claim arrives
    var feed = window.App.talkDock && window.App.talkDock.state ? window.App.talkDock.state().feed : null;
    var msgs = (feed && feed.team && feed.team.messages) || [];
    for (var i = 0; i < msgs.length; i++) {   // the hand-off sits in an actions group once the feed is folded
      var inside = msgs[i].kind === 'acts' ? msgs[i].acts || [] : [msgs[i]];
      for (var j = 0; j < inside.length; j++) if (inside[j].id === 'handed:' + partId) return String(inside[j].handed_to || '');
    }
    return '';
  }

  // The model of the left half: the live top-level parts in order (new first, then by when the team started building, parts nobody
  // builds last), the groundwork parts, the dropped part titles; every fact from the graph, the helpers and the version.
  function modelOf(ctx) {
    var ver = ctx.ver, graph = ctx.graph;
    if (!graph) return null;
    var parts = graph.parts || {}, parentOf = {}, kids = {};
    (graph.links || []).forEach(function (l) {
      if (l.link === 'PART_OF' && parts[l.from] && parts[l.to]) { parentOf[l.from] = l.to; if (parts[l.from] !== 'dropped') (kids[l.to] = kids[l.to] || []).push(l.from); }   // a dropped part does not count toward when its parent was started, as on Product
    });
    var names = partNames(graph, ver), notes = {}, reasons = {}, serving = servingOf(ctx);
    (ver.part_notes || []).forEach(function (n) { notes[n.part] = n.text; });
    (ver.drop_reasons || []).forEach(function (n) { reasons[n.part] = n.reason; });
    function under(id, fn, depth) {   // does fn hold for the part or any part under it
      if (fn(id)) return true;
      if ((depth || 0) > 20) return false;
      return (kids[id] || []).some(function (k) { return under(k, fn, (depth || 0) + 1); });
    }
    function startedAt(id) {
      var best = Infinity;
      under(id, function (x) {
        (serving[x] || []).forEach(function (s) { var t = ms(s.work.at); if (t != null && t < best) best = t; });
        return false;
      });
      return best;
    }
    function title(id) { return names[id] || id; }
    var live = Object.keys(parts).filter(function (id) { return parts[id] !== 'dropped' && !(parentOf[id] && parts[parentOf[id]] !== 'dropped'); });
    live.sort(function (a, b) {
      var na = parts[a] === 'new' ? 0 : 1, nb = parts[b] === 'new' ? 0 : 1;
      if (na !== nb) return na - nb;
      var sa = startedAt(a), sb = startedAt(b);
      if (sa !== sb) return sa === Infinity ? 1 : sb === Infinity ? -1 : sa - sb;
      return title(a).localeCompare(title(b), undefined, { numeric: true });
    });
    function row(id) {
      var hs = helpersOn(serving, id), handed = hs.length ? '' : handedTo(id);
      var owned = !ctx.helpers || hs.length > 0 || handed !== '' || under(id, function (x) { return helpersOn(serving, x).length > 0; });
      var who = hs.length ? { letter: U.helperLetter(hs[0]), name: String(hs[0].name || ''), more: hs.length - 1 }
        : handed ? { letter: U.first(handed), name: W.handed + handed, more: 0 } : null;
      return { id: id, title: title(id), desc: String(notes[id] || ''), owned: owned, who: who, builder: who ? who.name : '' };
    }
    var rows = [], ground = [];
    live.forEach(function (id) { (GROUNDWORK.test(title(id)) ? ground : rows).push(row(id)); });
    var dropped = Object.keys(parts).filter(function (id) { return parts[id] === 'dropped'; })
      .map(function (id) { return { id: id, title: title(id), why: String(reasons[id] || '') }; })
      .sort(function (a, b) { return a.title.localeCompare(b.title, undefined, { numeric: true }); });
    var replaces = !!(ver.replaces && ver.replaces.length);
    var tag = U.versionNumber(ctx.versions, ver.id);
    var signer = ver.signer ? U.personName(ver.signer) : '';
    var at = ver.at ? U.clockTime(ver.at) : '';
    var atPart = at ? ' at ' + at : '';
    var how = replaces ? 'the change' + (signer ? ' ' + signer : '') + (signer ? ' made' : ' confirmed') + atPart   // stand-in words (picks page)
      : (signer ? 'the first version, which ' + signer + ' made' + atPart : 'the first version, confirmed' + atPart);   // stand-in words (picks page)
    return { id: ver.id, name: String(ver.idea || ''), sentence: ver.product != null ? String(ver.product) : '', number: tag, how: how,
      rows: rows, ground: ground, dropped: replaces ? dropped : [] };
  }

  // ---- the answer of GET /api/product/drawing, and what is made of it ----
  function answerParts(ans) { return (ans && Array.isArray(ans.parts)) ? ans.parts : []; }
  function stateOfPart(ans, id) {   // 'live' (also when there is no answer yet), 'dropped', 'being-drawn' or 'not-placed'
    var ps = answerParts(ans);
    for (var i = 0; i < ps.length; i++) if (ps[i].id === id) return ps[i].state || 'live';
    return 'live';
  }
  function modelIndex(model) {   // part id -> its row (rows, groundwork, then the dropped)
    var by = {};
    model.dropped.forEach(function (d) { by[d.id] = { id: d.id, title: d.title, owned: true, builder: '', dropped: true }; });
    model.ground.concat(model.rows).forEach(function (r) { by[r.id] = r; });
    return by;
  }
  // the kit's parts: the answer's IN IT parts, with the plan's titles and builders; a live part nobody builds is `unowned`
  function kitParts(model, ans) {
    var by = modelIndex(model), under = {};
    model.ground.forEach(function (g) { under[g.id] = true; });
    return answerParts(ans).filter(function (p) {   // an underneath part has no spot, and a part nested in another waits with it (one placeholder)
      return !under[p.id] && !(p.parent && (p.state === 'being-drawn' || p.state === 'not-placed'));
    }).map(function (p) {
      var r = by[p.id], state = p.state || 'live';
      if (state === 'live' && r && !r.owned) state = 'unowned';
      return { id: p.id, title: String((r && r.title) || p.title || p.id), state: state, builder: r && r.builder ? r.builder : undefined };
    });
  }

  // ---- the left half ----
  function whoLine(r, parent) {
    var w = el('span', 'pd-w', '', parent);
    if (!r.owned) {
      el('span', 'pd-nd', '', w);
      el('span', 'pd-gapt', W.noOne, w);
    } else if (r.who) {
      el('span', 'pd-av', r.who.letter, w);
      el('span', 'pd-wn', r.who.name + (r.who.more > 0 ? ' +' + r.who.more : ''), w);
    }
    return w;
  }

  // The requirements view: every part with its whole description and who builds it, what sits underneath, what was dropped and why.
  function drawRequirements(left, model, ans, selected) {
    if (model.rows.length) el('div', 'pd-lab', W.inIt, left);
    var list = el('div', 'pd-rows', '', left);
    model.rows.forEach(function (r) {
      var st = stateOfPart(ans, r.id);
      var cls = 'pd-pr' + (!r.owned ? ' pd-gap' : '') + (selected === r.id ? ' pd-on' : '') + (st === 'being-drawn' || st === 'not-placed' ? ' pd-wait' : '');
      var row = el('div', cls, '', list);
      attr(attr(attr(row, 'data-part', r.id), 'role', 'button'), 'tabindex', '0');
      attr(row, 'aria-pressed', selected === r.id ? 'true' : 'false');
      var main = el('div', 'pd-main', '', row);
      var t = el('div', 'pd-t', r.title, main);
      if (st === 'being-drawn') el('span', 'pd-state', W.beingDrawn, t);
      if (st === 'not-placed') el('span', 'pd-state', W.notPlaced, t);
      if (r.desc !== '') el('div', 'pd-d', r.desc, main);
      whoLine(r, row);
    });
    if (model.ground.length) {
      el('div', 'pd-lab', W.under, left);
      var ul = el('div', 'pd-rows', '', left);
      model.ground.forEach(function (g) {
        var row = el('div', 'pd-ur' + (!g.owned ? ' pd-gap' : '') + (selected === g.id ? ' pd-on' : ''), '', ul);
        attr(attr(attr(row, 'data-part', g.id), 'role', 'button'), 'tabindex', '0');
        attr(row, 'aria-pressed', selected === g.id ? 'true' : 'false');
        var main = el('div', 'pd-main', '', row);
        el('div', 'pd-t', g.title, main);
        if (g.desc !== '') el('div', 'pd-d', g.desc, main);
        whoLine(g, row);
      });
    }
    if (model.dropped.length) {
      el('div', 'pd-lab', W.dropped, left);
      var dl = el('div', 'pd-rows', '', left);
      model.dropped.forEach(function (x) {
        var row = el('div', 'pd-dr', '', dl);
        var main = el('div', 'pd-main', '', row);
        el('div', 'pd-t ' + (stateOfPart(ans, x.id) === 'dropped' ? 'pd-gone' : 'pd-dropped'), x.title, main);   // struck while the drawing shown still has the part
        if (x.why !== '') el('div', 'pd-d', x.why, main);
      });
      var why = el('span', 'pd-lk pd-why', W.why, el('div', 'pd-whyline', '', left));
      attr(attr(attr(why, 'data-go', '#/change/' + enc(model.id)), 'role', 'link'), 'tabindex', '0');
    }
  }

  function drawLeft(model, ans, selected, view) {
    var left = S.left;
    var focus = null;   // the focused row keeps its focus through the redraw
    if (typeof document !== 'undefined' && document.activeElement && document.activeElement.getAttribute && S.left.contains &&
        S.left.contains(document.activeElement)) focus = document.activeElement.getAttribute('data-part');
    var scrolled = left.scrollTop;   // the left column scrolls; a redraw keeps it where it was
    clear(left);
    var prd = view === 'prd';
    var top = el('div', 'pd-top', '', left);
    if (prd) {
      var back = el('span', 'pd-back pd-lk', W.back, top);
      attr(attr(attr(back, 'data-go', '#/product'), 'role', 'link'), 'tabindex', '0');
      el('div', 'pd-name ov-name pd-head', W.req, top);
    } else {
      el('div', 'pd-name ov-name', model.name, top);
    }
    if (model.sentence !== '') el('div', 'pd-sent', model.sentence, top);
    if (!prd) {
      var ver = el('div', 'pd-ver', '', top);
      ver.appendChild(document.createTextNode(model.number != null ? 'Version ' + model.number + ', from ' : 'From '));   // stand-in words (picks page)
      var link = el('span', 'pd-lk', model.how, ver);
      attr(attr(attr(link, 'data-go', '#/change/' + enc(model.id)), 'role', 'link'), 'tabindex', '0');
      var n = model.rows.length;
      var req = el('div', 'pd-req', W.req + (n ? ' · ' + n + (n === 1 ? ' part' : ' parts') : ''), left);   // stand-in words (picks page)
      attr(attr(attr(req, 'data-go', '#/product/requirements'), 'role', 'link'), 'tabindex', '0');
    }
    if (prd) drawRequirements(left, model, ans, selected);
    if (focus != null && left.querySelectorAll) {
      var all = left.querySelectorAll('[data-part]');
      for (var i = 0; i < all.length; i++) if (all[i].getAttribute('data-part') === focus && all[i].focus) { all[i].focus(); break; }
    }
    if (scrolled) {
      left.scrollTop = scrolled;
      if (typeof window.requestAnimationFrame === 'function') window.requestAnimationFrame(function () { if (S && S.left === left && left.scrollTop !== scrolled) left.scrollTop = scrolled; });
    }
  }

  // ---- selecting ----
  function select(id) {   // the selected part is the address, as on the ordinary Product screen; pressing it again clears it
    var to = S.selected === id ? '#/product/requirements' : '#/product/' + enc(id);   // the requirements view, with the part selected or not
    window.App.go(to);
  }
  function selectFromRegion(id) {   // a press on a spot selects its part (and leaves it selected)
    if (S.selected !== id) window.App.go('#/product/' + enc(id));
  }

  // ---- the right half: the drawing, the line under it, the frame menu and the picture flow ----
  function labelOfFrame(name) {
    var fs = (window.App.productKit && window.App.productKit.FRAMES) || [];
    for (var i = 0; i < fs.length; i++) if (fs[i].name === name) return fs[i].label;
    return name;
  }

  function frameNames(ans) {
    var list = Array.isArray(ans.frames) ? ans.frames.filter(function (f) { return typeof f === 'string'; }) : [];
    return list;
  }

  // The overlay of boxes on a picture: one outlined box per region, amber when no one builds the part, accent when selected, grey when dropped.
  // It is its own element so a later slice can lay it over live content too.
  function regionMap(over, regions, model, ans, selected, quiet) {
    clear(over);
    var by = modelIndex(model);
    regions.forEach(function (r) {
      var row = by[r.part], st = stateOfPart(ans, r.part);
      var title = String((row && row.title) || r.part);
      var unowned = row && !row.dropped && !row.owned && st === 'live';
      var cls = 'pd-box' + (unowned ? ' pd-box-gap' : '') + (st === 'dropped' ? ' pd-box-gone' : '') + (selected === r.part ? ' pd-box-on' : '') +
        (quiet ? ' pd-box-quiet' : '');
      var b = el('div', cls, '', over);
      attr(b, 'data-part', r.part);
      if (!quiet) attr(attr(b, 'role', 'button'), 'tabindex', '0');
      b.style.left = pct(r.x); b.style.top = pct(r.y); b.style.width = pct(r.w); b.style.height = pct(r.h);
      if (selected === r.part && st !== 'dropped') el('span', 'pd-btag', title + (row && row.builder ? ' · ' + row.builder : ''), b);
      else if (unowned) el('span', 'pd-btag pd-btag-gap', title + ' · ' + W.noGround, b);
    });
  }

  function fitPicture(frame, holder, pic) {   // the picture's frame is the largest box of its shape inside the holder
    var hw = holder.clientWidth || 0, hh = holder.clientHeight || 0, w = Number(pic.width) || 0, h = Number(pic.height) || 0;
    if (!hw || !hh || !w || !h) return;
    var s = Math.min(hw / w, hh / h, 1.6);
    frame.style.width = Math.floor(w * s) + 'px';
    frame.style.height = Math.floor(h * s) + 'px';
  }

  function drawPicture(holder, model, ans, selected, pic, regions, boxing) {   // into the holder: the picture, its boxes, the parts not placed
    clear(holder);
    var wrap = el('div', 'pd-picwrap', '', holder);
    var frame = el('div', 'pd-picframe', '', wrap);
    var layerEl = el('div', 'pd-pic', '', frame);
    var over = el('div', 'pd-regions' + (boxing ? ' pd-regions-quiet' : ''), '', frame);
    var picture = { hash: pic.hash, ext: pic.ext, width: pic.width, height: pic.height };
    if (window.App.pins && window.App.pins.layer) {
      S.layer = window.App.pins.layer(layerEl, {
        picture: picture, pins: [], mode: boxing ? 'add' : 'view',
        onAdd: boxing ? function (box) { onBox(box); } : null
      });
    } else if (pic.url) {
      var img = el('img', 'pl2-img', '', layerEl);
      attr(img, 'src', pic.url); attr(img, 'alt', '');
    }
    regionMap(over, regions, model, ans, selected, boxing);
    if (!boxing) {
      over.addEventListener('click', function (e) {
        for (var n = e.target; n && n !== over; n = n.parentNode) {
          if (n.getAttribute && n.getAttribute('data-part') != null) { selectFromRegion(n.getAttribute('data-part')); return; }
        }
      });
    }
    fitPicture(frame, holder, pic);
    S.fit = function () { fitPicture(frame, holder, pic); };
    var placed = {};
    regions.forEach(function (r) { placed[r.part] = true; });
    var waiting = model.rows.filter(function (r) { return !placed[r.id] && stateOfPart(ans, r.id) !== 'dropped'; });
    if (waiting.length) {
      var side = el('div', 'pd-np', '', wrap);
      el('div', 'pd-nph', W.notPlacedHead, side);
      waiting.forEach(function (r) {
        var item = el('div', 'pd-npi' + (selected === r.id ? ' pd-on' : ''), r.title, side);
        attr(attr(attr(item, 'data-part', r.id), 'role', 'button'), 'tabindex', '0');
      });
    }
  }

  function showsLine(ans) {   // the line under the frame: the answer's, or for a picture "Picture from HH:MM" in this page's time
    if (ans.shows === 'picture' && ans.picture && ans.picture.at) return W.pictureFrom + U.clockTime(ans.picture.at);
    return String(ans.shows_line || '');
  }

  function liveOn() {   // the live frame: both switches on and its script loaded
    return !!(window.App.switchOn && window.App.switchOn('product_live') && window.App.switchOn('product_drawn') && window.App.productLive && window.App.productLive.sync);
  }

  function drawRight(model, ans) {
    var pick = S.pick;
    var holder = S.holder, foot = S.foot;
    var selected = S.selected;
    var boxing = pick && pick.stage === 'boxing';
    if (!ans) {
      var keyNone = 'none:' + (S.failed ? 'f' : 'w');
      if (S.rightKey === keyNone) return;
      S.rightKey = keyNone;
      destroyHandles();
      clear(holder); clear(foot);
      el('div', 'pd-quietmsg', S.failed ? W.unread : W.waiting, holder);
      return;
    }
    var parts = kitParts(model, ans);
    var key = JSON.stringify([ans.shows, ans.frame, ans.tree || null, ans.picture || null, ans.regions || [], parts, selected,
      boxing ? ['box', pick.index, pick.boxes] : 0, ans.can_record, ans.can_record_why, showsLine(ans), ans.frames, pick ? [pick.stage, pick.error, pick.hint] : 0, model.rows.length, S.frameError || '', S.notice || '',
      S.liveOn ? window.App.productLive.key() : 0]);
    if (S.rightKey === key) return;
    S.rightKey = key;
    var kit = window.App.productKit;
    // the holder: one element whose child is replaced; the live frame (product-live.js) takes it while a product runs or a picture of it shows
    var live = S.liveOn && !boxing ? window.App.productLive : null;
    S.liveShown = false;
    if (live && live.wants({ ans: ans })) {
      if (!live.holds(holder)) { destroyHandles(); clear(holder); }
      S.liveShown = live.mount(holder, { model: model, ans: ans, selected: selected, onSelect: selectFromRegion, regionMap: regionMap,
        titleOf: function (id) { var r = modelIndex(model)[id]; return String((r && r.title) || id); } });
    }
    if (S.liveShown) {
      S.kitDrawn = false;
    } else if (boxing || (ans.shows === 'picture' && ans.picture)) {
      destroyHandles();
      if (boxing) {
        var boxed = pick.boxes.map(function (b) { return { part: b.part, x: b.x, y: b.y, w: b.w, h: b.h }; });
        drawPicture(holder, model, ans, null, pick.info, boxed, true);
      } else {
        drawPicture(holder, model, ans, selected, ans.picture, Array.isArray(ans.regions) ? ans.regions : [], false);
      }
    } else if (kit && ans.tree) {
      var opts = { frame: ans.frame, tree: ans.tree, parts: parts, selected: selected, tags: true, onSelect: selectFromRegion };
      if (S.kitHandle && S.kitHolder === holder && S.kitDrawn) S.kitHandle.update(opts);
      else {
        destroyHandles();
        clear(holder);
        S.kitHandle = kit.render(holder, opts);
        S.kitHolder = holder;
      }
      S.kitDrawn = true;
    } else {
      destroyHandles();
      clear(holder);
      el('div', 'pd-quietmsg', W.unread, holder);
    }
    if (boxing) { S.kitDrawn = false; S.kitHandle = null; }
    drawFoot(model, ans);
  }

  function destroyHandles() {
    if (S.kitHandle && S.kitHandle.destroy) S.kitHandle.destroy();
    S.kitHandle = null; S.kitDrawn = false;
    if (S.layer && S.layer.destroy) S.layer.destroy();
    S.layer = null; S.fit = null;
  }

  function button(label, cls, onPress, parent) {
    var b = el('button', 'btn sm ' + (cls || ''), label, parent);
    attr(b, 'type', 'button');
    b.addEventListener('click', onPress);
    return b;
  }

  function drawFoot(model, ans) {
    var foot = S.foot, pick = S.pick;
    clear(foot);
    var line = el('div', 'pd-shows', '', foot);
    var acts = el('div', 'pd-acts', '', foot);
    var lv = !pick && S.liveOn ? window.App.productLive.foot(line, acts, { base: showsLine(ans) }) : null;   // the live frame's words and buttons, when it has any
    if (!pick && !lv) el('span', 'pd-shows-t', showsLine(ans), line);
    if (!pick && S.frameError) el('div', 'pd-err', S.frameError, line);
    if (!pick && S.notice) el('div', 'pd-why-not', S.notice, line);   // why nothing was recorded: only after a person tried, and only for a moment
    if (pick) { pickFoot(line, acts, model); return; }
    if (ans.shows !== 'picture' && (!lv || lv.menu)) {
      var names = frameNames(ans);
      if (names.length > 1) {
        var lab = el('label', 'pd-frames', '', acts);
        el('span', 'pd-frame-l', W.frame, lab);
        var sel = el('select', 'pd-frame', '', lab);
        attr(sel, 'aria-label', W.frame);
        names.forEach(function (n) {
          var o = el('option', '', labelOfFrame(n), sel);
          attr(o, 'value', n);
          if (n === ans.frame) attr(o, 'selected', 'selected');
        });
        sel.value = ans.frame;
        sel.addEventListener('change', function () { if (cannotRecord(ans)) { sel.value = ans.frame; return; } postFrame(sel.value); });
      }
    }
    if ((!lv || lv.picture) && picturesOn()) button(W.usePicture, '', function () { if (!cannotRecord(ans)) startPick('ask'); }, acts);   // pictures are Pins' routes: no button while `pins` is off
  }

  function pickFoot(line, acts, model) {
    var pick = S.pick;
    clear(line);
    if (pick.stage === 'ask') {
      el('span', 'pd-shows-t', W.askPicture + ' ', line);
      var ch = el('span', 'pd-lk', W.choose, line);
      attr(attr(ch, 'role', 'button'), 'tabindex', '0');
      ch.addEventListener('click', function () { chooseFile(); });
      el('span', 'pd-shows-t', '.', line);
      if (pick.error) el('div', 'pd-err', pick.error, line);
      button(W.cancel, 'ghost', cancelPick, acts);
    } else if (pick.stage === 'uploading' || pick.stage === 'saving') {
      el('span', 'pd-shows-t', W.saving, line);
    } else if (pick.stage === 'boxing') {
      var part = pick.parts[pick.index];
      var t = el('span', 'pd-boxing', '', line);
      el('b', '', W.box + (part ? part.title : ''), t);
      el('span', 'pd-count', ' ' + (pick.index + 1) + ' of ' + pick.parts.length, t);
      el('div', 'pd-shows-t', pick.hint || W.boxHelp, line);
      if (pick.error) el('div', 'pd-err', pick.error, line);
      button(W.skip, '', skipBox, acts);
      if (pick.error) button(W.save, 'pri', saveBoxes, acts);
      button(W.cancel, 'ghost', cancelPick, acts);
    }
  }

  // ---- reading the drawing ----
  function readUrl(verId) { return '/api/product/drawing?version=' + enc(verId); }

  function poll(verId) {   // one read, then the next while the screen is still being drawn
    var mine = S;
    mine.reading = true;
    window.App.get(readUrl(verId)).then(function (a) {
      if (S !== mine) return;
      if (mine.verId === verId) { mine.answer = a; mine.answerVer = verId; mine.failed = false; }
    }, function () { if (S === mine && mine.verId === verId) mine.failed = true; }).then(function () {
      if (S !== mine) return;
      mine.reading = false;
      if (mine.verId !== verId) return;
      if (now() - mine.lastDraw > ALIVE_MS) { mine.polling = false; leave(mine); return; }
      var running = mine.answer && mine.answer.sketch && mine.answer.sketch.state === 'running';
      mine.timer = setTimeout(function () { mine.timer = null; poll(verId); }, running ? POLL_MS : POLL_SLOW_MS);
    });
  }
  function readNow() {   // after a write: the new answer at once
    if (!S || !S.verId) return;
    if (S.timer) { clearTimeout(S.timer); S.timer = null; }
    if (!S.reading) poll(S.verId);
  }
  function leave(st) {   // the screen was left: nothing keeps reading, the kit lets go of its holder
    if (S !== st) return;
    if (st.timer) { clearTimeout(st.timer); st.timer = null; }
    destroyHandles();
    st.rightKey = null;
  }

  // ---- writes ----
  function reasonOf(r) {
    var b = r && r.body;
    return b && (b.reason || b.headline) ? String(b.reason || b.headline) : 'The server answered ' + (r ? r.status : 'nothing') + '.';   // stand-in words (picks page)
  }
  // Pictures are saved through Pins' routes, which answer only while the `pins` switch is on: with it off there is no "Use a picture" and paste and drop do nothing.
  function picturesOn() { return !!(window.App.pins && window.App.switchOn && window.App.switchOn('pins')); }
  // The frame menu and "Use a picture" are there. When a person tries one and nothing can be recorded, the answer's reason
  // shows as a short line under the drawing, until the next try or NOTICE_MS.
  function cannotRecord(ans) {
    if (!ans || ans.can_record !== false) return false;
    showNotice(String(ans.can_record_why || ''));
    return true;
  }
  function showNotice(text) {
    var st = S;
    if (!st) return;
    if (st.noticeTimer) clearTimeout(st.noticeTimer);
    st.notice = text;
    st.noticeTimer = setTimeout(function () { st.noticeTimer = null; st.notice = ''; st.rightKey = null; if (S === st) window.App.redraw(); }, NOTICE_MS);
    st.rightKey = null;
    window.App.redraw();
  }
  function postFrame(frame) {
    var st = S;
    if (st.notice) { st.notice = ''; if (st.noticeTimer) { clearTimeout(st.noticeTimer); st.noticeTimer = null; } }
    window.App.post('/api/product/drawing/frame', { version: st.verId, frame: frame }).then(function (r) {
      if (S !== st) return;
      st.frameError = r.status >= 400 ? reasonOf(r) : '';
      st.rightKey = null;   // the foot and the menu draw again: the menu returns to the frame actually shown
      readNow();
      window.App.redraw();
    }, function () { if (S === st) readNow(); });
  }

  // ---- the picture flow: paste or drop, save the picture, box each part one at a time, save the boxes ----
  function startPick(stage) {
    S.pick = { stage: stage, parts: [], index: 0, boxes: [], info: null, picture: null, error: '', hint: '' };
    S.rightKey = null;
    window.App.redraw();
  }
  function cancelPick() { S.pick = null; S.rightKey = null; window.App.redraw(); }
  function chooseFile() {
    var inp = el('input', '');
    attr(attr(inp, 'type', 'file'), 'accept', 'image/png,image/jpeg');
    inp.addEventListener('change', function () { var f = inp.files && inp.files[0]; if (f) takePicture(f); });
    inp.click();
  }
  function takePicture(blob) {
    var st = S;
    if (!st || !st.answer || st.answer.can_record === false || !picturesOn()) return;
    st.pick = { stage: 'uploading', parts: [], index: 0, boxes: [], info: null, picture: null, error: '', hint: '' };
    st.rightKey = null;
    window.App.redraw();
    window.App.pins.upload(blob).then(function (info) {
      if (S !== st || !st.pick) return null;
      return window.App.post('/api/pictures/record', { hash: info.hash, ext: info.ext, source: 'pasted' }).then(function (r) {
        if (S !== st || !st.pick) return;
        if (r.status === 200 && r.body && r.body.picture) {
          var model = st.model;
          var rows = model ? model.rows : [];   // the IN IT parts: an underneath part has no spot to box
          st.pick = { stage: rows.length ? 'boxing' : 'ask', parts: rows.map(function (x) { return { id: x.id, title: x.title }; }), index: 0, boxes: [],
            info: { hash: info.hash, ext: info.ext, width: info.width, height: info.height }, picture: r.body.picture, error: '', hint: '' };
          if (!rows.length) st.pick.error = 'There are no parts to box.';   // stand-in words (picks page)
        } else st.pick = { stage: 'ask', parts: [], index: 0, boxes: [], info: null, picture: null, error: reasonOf(r), hint: '' };
        st.rightKey = null;
        window.App.redraw();
      });
    }).then(null, function (e) {
      if (S !== st) return;
      st.pick = { stage: 'ask', parts: [], index: 0, boxes: [], info: null, picture: null, error: String((e && e.message) || 'The picture could not be saved.'), hint: '' };   // stand-in words (picks page)
      st.rightKey = null;
      window.App.redraw();
    });
  }
  function onBox(box) {   // the box tool gave a box for the part being asked about
    var pick = S && S.pick;
    if (!pick || pick.stage !== 'boxing') return;
    if (!(box.w > 0 && box.h > 0)) { pick.hint = W.clickNotBox; S.rightKey = null; window.App.redraw(); return; }
    var part = pick.parts[pick.index];
    pick.boxes.push({ part: part.id, x: box.x, y: box.y, w: box.w, h: box.h });
    advance();
  }
  function skipBox() { advance(); }
  function advance() {
    var pick = S.pick;
    pick.index += 1; pick.hint = ''; pick.error = '';
    S.rightKey = null;
    if (pick.index >= pick.parts.length) { saveBoxes(); return; }
    window.App.redraw();
  }
  function saveBoxes() {
    var st = S, pick = st.pick;
    if (!pick) return;
    pick.stage = 'saving'; pick.error = '';
    st.rightKey = null;
    window.App.redraw();
    window.App.post('/api/product/drawing/picture', { version: st.verId, picture: pick.picture, regions: pick.boxes }).then(function (r) {
      if (S !== st) return;
      if (r.status < 400 && r.body && r.body.drawing) { st.pick = null; st.rightKey = null; readNow(); window.App.redraw(); return; }
      pick.stage = 'boxing'; pick.index = pick.parts.length - 1; pick.error = reasonOf(r);
      st.rightKey = null;
      window.App.redraw();
    }, function () {
      if (S !== st) return;
      pick.stage = 'boxing'; pick.index = pick.parts.length - 1; pick.error = 'The server could not be reached.';   // stand-in words (picks page)
      st.rightKey = null;
      window.App.redraw();
    });
  }

  // ---- the page's listeners, made once ----
  function alive() { return !!S && now() - S.lastDraw < ALIVE_MS * 2 && !!S.root; }
  function inField(e) {
    var t = e && e.target;
    if (!t) return false;
    var tag = String(t.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || t.isContentEditable) return true;
    return !!(t.closest && t.closest('#td'));   // the Talk dock takes its own pastes
  }
  function onKey(e) {
    if (!alive()) return;
    if (e.key === 'Escape') {
      if (S.pick) { cancelPick(); return; }
      if (S.selected) { if (inField(e)) return; window.App.go('#/product/requirements'); }
      return;
    }
    if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.getAttribute && e.target.getAttribute('data-part') != null && S.root && S.root.contains && S.root.contains(e.target)) {
      if (e.preventDefault) e.preventDefault();
      select(e.target.getAttribute('data-part'));
    }
  }
  function onPaste(e) {
    if (!alive() || inField(e) || !picturesOn() || !S.answer) return;
    var blob = window.App.pins.imageFrom(e);
    if (!blob) return;
    if (e.preventDefault) e.preventDefault();
    if (cannotRecord(S.answer)) return;
    takePicture(blob);
  }
  function onClickRoot(e) {   // a press on a row (or a quiet part name) selects its part
    for (var n = e.target; n && n !== S.root; n = n.parentNode) {
      if (n.getAttribute && n.getAttribute('data-part') != null && n.getAttribute('data-go') == null) {
        var inLeft = S.left.contains ? S.left.contains(n) : true;
        var inNp = n.className && String(n.className).indexOf('pd-npi') >= 0;
        if (inLeft || inNp) { select(n.getAttribute('data-part')); return; }
      }
      if (n.getAttribute && n.getAttribute('data-go') != null) return;   // links go where they say (the page's own listener)
    }
  }
  var listening = false;
  function listen() {
    if (listening || typeof document === 'undefined' || !document.addEventListener) return;
    listening = true;
    document.addEventListener('keydown', onKey);
    document.addEventListener('paste', onPaste);
  }

  function build(el_) {
    var root = el('div', 'pd');
    var left = el('div', 'pd-text', '', root);
    var right = el('div', 'pd-draw', '', root);
    var stage = el('div', 'pd-stage', '', right);
    var holder = el('div', 'pd-holder', '', stage);
    var foot = el('div', 'pd-foot', '', right);
    S.root = root; S.left = left; S.right = right; S.holder = holder; S.foot = foot;
    root.addEventListener('click', onClickRoot);
    right.addEventListener('dragover', function (e) { if (e.preventDefault) e.preventDefault(); });
    right.addEventListener('drop', function (e) {
      if (!picturesOn() || !S.answer) return;
      var blob = window.App.pins.imageFrom(e);
      if (!blob) return;
      if (e.preventDefault) e.preventDefault();
      if (cannotRecord(S.answer)) return;
      takePicture(blob);
    });
    clear(el_);
    el_.appendChild(root);
    el_._html = NS_MARK;
    if (typeof window.ResizeObserver === 'function') {
      var ro = new window.ResizeObserver(function () { if (S && S.fit) S.fit(); });
      ro.observe(holder);
      S.ro = ro;
    }
  }

  function draw(el_, ctx) {
    var kit = window.App.productKit;
    if (!ctx || !ctx.ver || !kit || !window.App.get) return false;   // no version yet: Product draws its empty state
    if (!S || S.el !== el_ || el_.firstChild !== S.root) {
      if (S) leave(S);
      if (S && S.ro && S.ro.disconnect) S.ro.disconnect();
      S = { el: el_, verId: null, answer: null, answerVer: null, failed: false, pick: null, rightKey: null, leftKey: null, timer: null, reading: false,
        lastDraw: 0, selected: null, model: null, kitHandle: null, kitDrawn: false, layer: null, fit: null, liveOn: false, liveShown: false };
      build(el_);
      listen();
    }
    S.lastDraw = now();
    S.liveOn = liveOn();
    if (S.liveOn) window.App.productLive.sync(ctx.ver.id, { redraw: function () { if (S) { S.rightKey = null; window.App.redraw(); } } });
    var param = ctx.params && ctx.params[0] ? String(ctx.params[0]) : null;   // `#/product/requirements` is the view itself, never a part id
    var selected = param === REQUIREMENTS ? null : param;
    var view = param ? 'prd' : 'main';
    S.selected = selected;
    if (S.verId !== ctx.ver.id) {
      S.verId = ctx.ver.id;
      if (S.timer) { clearTimeout(S.timer); S.timer = null; }
      S.pick = null; S.notice = ''; S.frameError = '';
    }
    if (!S.timer && !S.reading) poll(S.verId);
    var model = modelOf(ctx);
    S.model = model || { id: ctx.ver.id, name: String(ctx.ver.idea || ''), sentence: String(ctx.ver.product || ''), number: null, how: '', rows: [], ground: [], dropped: [] };
    var ans = S.answer;   // an older version's answer stays until the asked version's arrives
    var leftKey = JSON.stringify([S.model, selected, view, ans ? answerParts(ans).map(function (p) { return [p.id, p.state]; }) : null]);
    if (S.leftKey !== leftKey) { S.leftKey = leftKey; drawLeft(S.model, ans, selected, view); }
    drawRight(S.model, ans);
    el_._html = NS_MARK;
    return true;
  }

  window.App.productDrawn = { draw: draw, _modelOf: modelOf, _kitParts: kitParts };
})();
