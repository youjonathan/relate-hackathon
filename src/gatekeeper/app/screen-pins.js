// The Pins screen (#/pins, #/pins/<picture id>), shown only while the switch `pins` is on: the team's pictures and the pins
// on them (docs/pins.md). Open pins come first, then done and won't do; each row shows the picture small with its marks, the
// words, who it went to and whether each heard it, the replies and the buttons. A person pastes (Cmd+V) or drops a
// screenshot, picks its part, and it opens big: a click drops a point, a drag draws a box, the words go in a small box beside
// the mark, and the saved pin uploads the drawn copy (the picture with every numbered mark) with it. A page address can be
// pinned too (the capture route). Reads GET /api/pins; every write goes through the routes in docs/pins.md. Every text from
// the server is set through esc, never as markup. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  var EVERY_MS = 5000;           // the pins are read again this often while the screen is shown
  var CAPTURE_EVERY_MS = 1500;   // a capture's progress is read again this often

  function T7() { return !!(App.switchOn && App.switchOn('tabs_seven')); }   // the screen is called Design with the switch on
  function home() { return T7() ? '#/design' : '#/pins'; }

  // stand-in words (picks page)
  var W = {
    get heading() { return T7() ? 'Design' : 'Pins'; },
    lead: 'Notes dropped on a picture, kept with the picture and the spot.',
    unreadable: 'The pins could not be read just now.',
    drop: 'Paste a screenshot with Cmd+V, or drop one here.',
    dropEmpty: 'Paste a screenshot to start.',
    dropEmptyMore: 'Click a spot or drag a box on it, then write what should change.',
    emptyTitle: 'No pins yet',
    uploading: 'Saving the picture…',
    uploadFailed: 'The picture was not saved: ',
    ready: 'Picture saved. Which part is it about?',
    noPart: 'Not about one part',
    pickPart: 'Pick a part',
    cardPart: 'About which part?',
    needPart: 'Pick the part this is about, or choose “Not about one part”.',
    unrouted: 'No helper hears this until someone takes a part',
    open: 'Open the picture',
    recording: 'Opening…',
    recordFailed: 'The picture was not kept: ',
    discard: 'Discard',
    addressPh: 'localhost address of a page',
    captureBtn: 'Pin this screen',
    capturing: 'Taking the picture',
    captureFailed: 'The picture was not taken: ',
    captureAbout: 'Part',
    pictures: 'Pictures',
    pictureCount: ['1 pin', ' pins'],
    onItsWay: 'On its way from another laptop',
    back: 'All pins',
    bigHint: 'Click a spot to drop a pin, or drag to draw a box.',
    bigHintView: 'Click a numbered mark to see its pin.',
    bigMissing: 'There is no such picture here.',
    cardPh: 'What should change here?',
    helperLabel: 'Also tell',
    helperNone: 'Only the helpers on this part',
    save: 'Save pin',
    saving: 'Saving…',
    cancel: 'Cancel',
    cardHint: 'Cmd+Enter saves',
    needWords: 'Write what should change.',
    notSaved: 'The pin was not saved: ',
    filterPart: 'Part',
    filterPerson: 'Person',
    allParts: 'All parts',
    everyone: 'Everyone',
    groupOpen: 'Open',
    groupDone: 'Done and won’t do',
    nothingMatches: 'No pin matches this filter.',
    state: { open: 'Open', heard: 'Heard', done: 'Done', wont: 'Won’t do' },
    sentTo: 'Sent to ',
    heardAt: 'heard ',
    notHeard: 'not heard yet',
    offerPre: '',
    offerMid: ' changed files on ',
    offerPost: ' after hearing it',
    offerSomeone: 'A helper',
    offerThisPart: 'this part',
    done: 'Done',
    markDone: 'Mark done',
    wont: 'Won’t do',
    reopen: 'Reopen',
    replyPh: 'Reply',
    reply: 'Send',
    helperTag: 'helper',
    drawnLink: 'The picture the helper saw',
    stateFailed: 'That did not change: ',
    replyFailed: 'The reply was not sent: ',
    unreached: 'The server could not be reached.',
    source: { pasted: 'Pasted picture', 'demo-step': 'Demo step', 'video-frame': 'Video frame', capture: 'Captured screen' },
    notAPicture: 'Only a PNG or JPEG picture can be pinned.',
    optionsLabel: 'Show me options',
    optionsAgain: 'Pin for another round of options',
    optionsHead: 'Options for this picture',
    optionsFor: 'Options for pin ',
    optionsWaiting: 'The versions are being made.',
    optionsUnowned: 'No helper works on this part yet, so the versions wait for one.'
  };

  // the words that tick "Show me options" while the person has not touched the box (design.LOOK_WORDS and design.OPTION_WORDS)
  var OPTION_RE = /\b(?:look|looks|ugly|design|layout|colour|color|spacing|font|style|cramped|cluttered|align|prettier|options)\b/i;

  var NONE = 'none';   // the explicit "not about one part" choice

  var S = null;   // the shown screen's state; null when it is not shown

  function fresh() {
    return { ans: null, loaded: false, bad: false, filter: { part: '', person: '' }, vals: {}, unrouted: {}, bigId: null, mark: null, selected: null,
      saving: false, err: '', draft: null, cap: null, busy: {}, foot: {}, layers: {}, design: null, compares: {} };
  }

  function reason(r) {
    var b = r && r.body;
    if (r && r.status === 503 && App.noConfirmLine()) return App.noConfirmLine();   // no person on a judge's own copy: how to get one
    return b && b.reason ? String(b.reason) : 'The server answered ' + (r ? r.status : 'nothing') + '.';
  }
  function domId(s) { return String(s).replace(/[^A-Za-z0-9_-]/g, '_'); }
  function list(x) { return Array.isArray(x) ? x : []; }
  function canRecord() { return !!(S && S.ans && S.ans.can_record); }
  function optionsOn() { return App.switchOn('pins_options') && !!App.compare; }   // "Show me options" and the compare strip exist only with this switch on
  function isVersion(pic) { return !!pic && pic.source === 'design-version'; }
  function optionsTicked(pic) {   // fixed on a version's picture; else the person's own tick, else the words decide
    if (isVersion(pic)) return true;
    return S.vals.options !== undefined ? !!S.vals.options : OPTION_RE.test(String(S.vals.words || ''));
  }

  // ---- reading ----
  function read(mounted) {
    return App.get('/api/pins').then(function (a) {
      if (S !== mounted) return;
      mounted.ans = a; mounted.loaded = true; mounted.bad = false;
      App.redraw();
      readDesign(mounted);
    }, function () {
      if (S === mounted && !mounted.loaded) { mounted.bad = true; App.redraw(); }   // later failures keep the last good answer
    });
  }

  // the design rounds started by a pin on the big picture, each with its compare (GET /api/design, then GET /api/design/<id>)
  function readDesign(mounted) {
    if (S !== mounted || !mounted.bigId || !optionsOn()) return Promise.resolve();
    return App.get('/api/design').then(function (d) {
      if (S !== mounted) return null;
      mounted.design = d;
      var rs = list(d && d.rounds).filter(function (r) { return r.pin && r.pin.picture === mounted.bigId && (r.state === 'ready' || r.state === 'picked'); });
      return Promise.all(rs.map(function (r) {
        return App.get('/api/design/' + encodeURIComponent(r.id)).then(function (a) { if (S === mounted && a && a.compare) mounted.compares[r.id] = a.compare; }, function () { /* the next read tries again */ });
      }));
    }).then(function () { if (S === mounted) App.redraw(); }, function () { /* keep the last good answer */ });
  }

  function poll(mounted) {
    read(mounted).then(function () {
      if (S === mounted) setTimeout(function () { poll(mounted); }, EVERY_MS);
    });
  }

  function pictureById(id) {
    var ps = list(S && S.ans && S.ans.pictures);
    for (var i = 0; i < ps.length; i++) if (ps[i].id === id) return ps[i];
    return null;
  }
  function pinsOn(pictureId) { return list(S.ans.pins).filter(function (p) { return p.picture === pictureId; }); }
  function pinById(id) {
    var ps = list(S && S.ans && S.ans.pins);
    for (var i = 0; i < ps.length; i++) if (ps[i].id === id) return ps[i];
    return null;
  }
  function isOpen(p) { return p.state !== 'done' && p.state !== 'wont'; }
  function marksOf(pins) {   // what the layer is given
    return pins.map(function (p) {
      return { id: p.id, n: p.n, x: Number(p.x), y: Number(p.y), w: Number(p.w), h: Number(p.h), words: p.words, state: p.state };
    });
  }
  function cardPart(pic) {   // the part the new pin is about: the person's pick, else the picture's own first part, else none picked yet
    if (S.vals.cardPart != null) return S.vals.cardPart;
    var own = list(pic.parts)[0];
    return own ? own.id : '';
  }
  function nextN(pictureId) {
    return pinsOn(pictureId).reduce(function (m, p) { return Math.max(m, Number(p.n) || 0); }, 0) + 1;
  }
  function titleOf(pic) {
    var t = pic.step_title || pic.address || list(pic.parts).map(function (p) { return p.title; }).join(', ');
    return t || W.source[pic.source] || '';
  }

  // ---- the list ----
  function people() {
    var seen = {}, out = [];
    function add(n) { if (n && !seen[n]) { seen[n] = 1; out.push(n); } }
    var helpers = {};   // the answer's people include whoever replied; a helper's reply names a helper, not a person
    list(S.ans.pins).forEach(function (p) {
      list(p.replies).forEach(function (r) { if (r.agent && r.by) helpers[r.by] = 1; });
    });
    list(S.ans.pins).forEach(function (p) { add(p.by); });
    list(S.ans.people).forEach(function (p) {
      var n = typeof p === 'string' ? p : p && (p.name || p.id);
      if (!helpers[n]) add(n);
    });
    return out;
  }
  function shown() {
    var f = S.filter;
    var rows = list(S.ans.pins).map(function (p, i) { return { p: p, i: i }; }).filter(function (r) {
      var p = r.p;
      if (S.bigId && p.picture !== S.bigId) return false;
      if (f.part && !list(p.parts).some(function (x) { return x.id === f.part; })) return false;
      if (f.person && p.by !== f.person) return false;
      return true;
    });
    rows.sort(function (a, b) {
      var oa = isOpen(a.p) ? 0 : 1, ob = isOpen(b.p) ? 0 : 1;
      if (oa !== ob) return oa - ob;
      return String(b.p.at || '').localeCompare(String(a.p.at || '')) || a.i - b.i;   // newest first
    });
    return rows.map(function (r) { return r.p; });
  }

  function options(items, value, firstLabel) {
    var h = '<option value=""' + (value ? '' : ' selected') + '>' + esc(firstLabel) + '</option>';
    items.forEach(function (it) {
      h += '<option value="' + esc(it.id) + '"' + (it.id === value ? ' selected' : '') + '>' + esc(it.title) + '</option>';
    });
    return h;
  }
  function toolbar() {
    var parts = list(S.ans.parts).map(function (p) { return { id: p.id, title: p.title }; });
    var ppl = people().map(function (n) { return { id: n, title: n }; });
    var open = list(S.ans.pins).filter(isOpen).length;
    return '<div class="pn-bar"><label class="pn-fl s12 t3">' + esc(W.filterPart) +
      '<select class="pn-sel" data-pn-sel="filter-part" aria-label="' + esc(W.filterPart) + '">' + options(parts, S.filter.part, W.allParts) + '</select></label>' +
      '<label class="pn-fl s12 t3">' + esc(W.filterPerson) +
      '<select class="pn-sel" data-pn-sel="filter-person" aria-label="' + esc(W.filterPerson) + '">' + options(ppl, S.filter.person, W.everyone) + '</select></label>' +
      '<span class="grow"></span><span class="pn-cnt s12 t3">' + esc(U.plural(open, 'open pin', 'open pins')) + '</span></div>';
  }

  function offerReason(p) {
    var names = list(p.to).filter(function (t) { return t.heard; }).map(function (t) { return t.name; });
    var part = list(p.parts)[0];
    return W.offerPre + (names.length ? names.join(' and ') : W.offerSomeone) + W.offerMid + (part ? part.title : W.offerThisPart) + W.offerPost;
  }
  function btn(label, attrs, cls) {
    return '<button type="button" class="btn sm' + (cls ? ' ' + cls : '') + '" ' + attrs + '>' + esc(label) + '</button>';
  }
  function row(p) {
    var pic = pictureById(p.picture);
    var busy = !!S.busy[p.id], foot = S.foot[p.id];
    var thumb;
    if (!pic) thumb = '';
    else if (pic.here === false) thumb = '<div class="pn-away s12 t3">' + esc(W.onItsWay) + '</div>';
    else thumb = '<div class="pn-thumb" data-go="' + home() + '/' + encodeURIComponent(pic.id) + '"><div class="pn-lay" id="pn-th-' + domId(p.id) + '"></div></div>';
    var h = '<li class="pn-row' + (isOpen(p) ? '' : ' pn-fin') + '" data-pin="' + esc(p.id) + '">' + thumb + '<div class="pn-body">';
    h += '<div class="pn-top"><span class="pn-num">' + esc(p.n) + '</span><span class="pn-words">' + esc(p.words) + '</span>' +
      '<span class="pill pn-st pn-st-' + esc(p.state) + '">' + esc(W.state[p.state] || p.state) + '</span></div>';
    var meta = [p.by, U.clockTime(p.at)].concat(list(p.parts).map(function (x) { return x.title; })).filter(Boolean);
    h += '<div class="pn-meta s12 t3">' + esc(meta.join(' · ')) + '</div>';
    if (list(p.to).length) {
      h += '<div class="pn-to s12">' + list(p.to).map(function (t) {
        return '<span class="pn-chip' + (t.heard ? ' pn-heard' : '') + '"><b>' + esc(t.name) + '</b> ' +
          esc(t.heard ? W.heardAt + (U.clockTime(t.heard_at) || '') : W.notHeard) + '</span>';
      }).join('') + '</div>';
    }
    if (p.unrouted === true || S.unrouted[p.id] || (isOpen(p) && !list(p.parts).length)) h += '<div class="pn-unrouted s12 t3">' + esc(W.unrouted) + '</div>';
    if (p.offer_done && isOpen(p)) h += '<div class="pn-offer s12">' + esc(offerReason(p)) + '</div>';
    if (list(p.replies).length) {
      h += '<ul class="pn-thread">' + list(p.replies).map(function (r) {
        return '<li class="pn-reply"><b>' + esc(r.by) + '</b>' + (r.agent ? ' <span class="tag">' + esc(W.helperTag) + '</span>' : '') +
          ' <span class="pn-rw">' + esc(r.words) + '</span></li>';
      }).join('') + '</ul>';
    }
    if (p.drawn_url && p.drawn_here !== false) h += '<div class="pn-drawn s12"><a href="' + esc(p.drawn_url) + '" target="_blank" rel="noopener">' + esc(W.drawnLink) + '</a></div>';
    if (canRecord()) {
      var dis = busy ? ' disabled' : '';
      var acts = '';
      if (isOpen(p)) {
        acts += p.offer_done ? btn(W.markDone, 'data-pn="state" data-state="done" data-pin="' + esc(p.id) + '"' + dis, 'pri')
          : btn(W.done, 'data-pn="state" data-state="done" data-pin="' + esc(p.id) + '"' + dis);
        acts += btn(W.wont, 'data-pn="state" data-state="wont" data-pin="' + esc(p.id) + '"' + dis);
      } else {
        acts += btn(W.reopen, 'data-pn="state" data-state="open" data-pin="' + esc(p.id) + '"' + dis);
      }
      h += '<div class="pn-acts">' + acts + '</div>';
      h += '<div class="pn-rrow"><input type="text" class="pn-in" data-field="reply:' + esc(p.id) + '" placeholder="' + esc(W.replyPh) + '" aria-label="' + esc(W.replyPh) + '" maxlength="500">' +
        btn(W.reply, 'data-pn="reply" data-pin="' + esc(p.id) + '"' + dis) + '</div>';
    }
    if (foot) h += '<div class="pn-foot s12 red" role="status">' + esc(foot) + '</div>';
    return h + '</div></li>';
  }

  // ---- adding: the paste box, the capture, the picture strip ----
  function partOptions(value) { return options(list(S.ans.parts), value, W.noPart); }   // the capture's picker: no part is fine there
  // a picture with no part reaches no helper, so the person picks one, or says "none" on purpose as the last choice
  function pickOptions(value) {
    var h = '<option value=""' + (value ? '' : ' selected') + ' disabled>' + esc(W.pickPart) + '</option>';
    list(S.ans.parts).forEach(function (it) {
      h += '<option value="' + esc(it.id) + '"' + (it.id === value ? ' selected' : '') + '>' + esc(it.title) + '</option>';
    });
    return h + '<option value="' + NONE + '"' + (value === NONE ? ' selected' : '') + '>' + esc(W.noPart) + '</option>';
  }
  // the pasted picture on its way in: uploading, then which part, then open (also shown on a picture's own address)
  function draftHtml(d) {
    if (d.status === 'uploading') return '<div class="pn-draft"><span class="t2">' + esc(W.uploading) + '</span></div>';
    if (d.status === 'ready' || d.status === 'recording') {
      return '<div class="pn-draft"><img class="pn-prev" alt="" src="' + esc(App.pins.url(d.info)) + '"><div class="pn-dcol"><div class="t2">' + esc(W.ready) + '</div>' +
        '<select class="pn-sel" data-pn-sel="draft-part" aria-label="' + esc(W.captureAbout) + '">' + pickOptions(d.part || '') + '</select>' +
        (d.pick ? '<div class="pn-foot s12 red" role="status">' + esc(W.needPart) + '</div>' : '') +
        '<div class="pn-acts">' + btn(d.status === 'recording' ? W.recording : W.open, 'data-pn="draft-open"' + (d.status === 'recording' ? ' disabled' : ''), 'pri') +
        btn(W.discard, 'data-pn="draft-drop"' + (d.status === 'recording' ? ' disabled' : '')) + '</div></div></div>';
    }
    return '';
  }
  function addHtml(empty) {
    if (!canRecord()) return '<div class="pn-why note" role="status">' + esc(App.noConfirmLine() || S.ans.why || '') + '</div>';
    var h = '<div class="pn-add">';
    var d = S.draft;
    if (d && draftHtml(d)) {
      h += draftHtml(d);
    } else {
      h += '<div class="pn-drop' + (empty ? ' pn-empty' : '') + '">';
      if (empty) {
        h += '<span class="ic">' + U.ico(U.ICON.pins || '') + '</span><b>' + esc(W.emptyTitle) + '</b><span class="t2">' + esc(W.dropEmpty) + '</span><span class="s12 t3">' + esc(W.dropEmptyMore) + '</span>';
      } else {
        h += '<span class="t2">' + esc(W.drop) + '</span>';
      }
      h += '</div>';
      if (d && d.status === 'failed') h += '<div class="pn-foot s12 red" role="status">' + esc(W.uploadFailed + d.why) + '</div>';
    }
    var c = S.cap, running = c && c.state === 'running';
    h += '<div class="pn-capture"><input type="text" class="pn-in" data-field="address" placeholder="' + esc(W.addressPh) + '" aria-label="' + esc(W.addressPh) + '" maxlength="500">' +
      '<select class="pn-sel" data-pn-sel="capture-part" aria-label="' + esc(W.captureAbout) + '">' + partOptions(S.vals.capturePart || '') + '</select>' +
      btn(W.captureBtn, 'data-pn="capture"' + (running ? ' disabled' : '')) + '</div>';
    if (running) h += '<div class="pn-foot s12 t3" role="status">' + esc(W.capturing) + '</div>';
    if (c && c.state === 'failed') h += '<div class="pn-foot s12 red" role="status">' + esc(W.captureFailed + (c.why || '')) + '</div>';
    return h + '</div>';
  }
  function strip() {
    var pics = list(S.ans.pictures).slice().sort(function (a, b) { return String(b.at || '').localeCompare(String(a.at || '')); });
    if (!pics.length) return '';
    var h = '<h2 class="pn-h2" style="font-family:var(--font-heading);font-weight:var(--weight-heading)">' + esc(W.pictures) + '</h2><ul class="pn-strip">';
    pics.forEach(function (pic) {
      var n = pinsOn(pic.id).length;
      h += '<li class="pn-pic' + (pic.id === S.bigId ? ' on' : '') + '" data-go="' + home() + '/' + encodeURIComponent(pic.id) + '">' +
        (pic.here === false ? '<div class="pn-away s12 t3">' + esc(W.onItsWay) + '</div>' : '<img class="pn-pimg" alt="" src="' + esc(App.pins.url(pic)) + '">') +
        '<div class="pn-pcap s12 t2">' + esc(titleOf(pic)) + '</div><div class="pn-pn s12 t3">' + esc(n === 1 ? W.pictureCount[0] : n + W.pictureCount[1]) + '</div></li>';
    });
    return h + '</ul>';
  }

  // ---- the big picture ----
  function bigHtml() {
    var pic = pictureById(S.bigId);
    var h = '<div class="pn-big"><div class="pn-bighead"><span class="pn-back" data-go="' + home() + '" role="link" tabindex="0">' + U.ico('<path d="M8.5 3.5L5 7l3.5 3.5"/>') + esc(W.back) + '</span>' +
      (pic ? '<span class="pn-bigtitle">' + esc(titleOf(pic)) + '</span>' : '') + '</div>';
    if (!pic) return h + '<div class="note">' + esc(S.loaded ? W.bigMissing : '') + '</div></div>';
    if (pic.here === false) return h + '<div class="pn-away s12 t3">' + esc(W.onItsWay) + '</div></div>';
    var add = canRecord();
    var lw = Number(pic.width);   // the holder is as wide as the picture will be (up to the page), so the stage and the card keep their size while the picture loads
    h += '<div class="pn-stage"><div class="pn-lay" id="pn-big"' + (lw > 0 && isFinite(lw) ? ' style="width:min(100%,' + Math.round(lw) + 'px)"' : '') + '></div>';
    if (add && S.mark) {
      h += '<div class="pn-card">' +
        '<textarea class="pn-in pn-ta" data-field="words" placeholder="' + esc(W.cardPh) + '" aria-label="' + esc(W.cardPh) + '" maxlength="500" rows="3"></textarea>' +
        '<label class="pn-fl s12 t2">' + esc(W.cardPart) + '<select class="pn-sel" data-pn-sel="card-part" aria-label="' + esc(W.cardPart) + '">' +
        pickOptions(cardPart(pic)) + '</select></label>' +
        '<label class="pn-fl s12 t2">' + esc(W.helperLabel) + '<select class="pn-sel" data-pn-sel="helper" aria-label="' + esc(W.helperLabel) + '">' +
        options(list(S.ans.helpers).map(function (x) { return { id: x.id, title: x.name }; }), S.vals.helper || '', W.helperNone) + '</select></label>' +
        (optionsOn() ? '<label class="pn-fl s12 t2 pn-opt"><input type="checkbox" data-pn-chk="options"' + (optionsTicked(pic) ? ' checked' : '') + (isVersion(pic) ? ' disabled' : '') + '> ' +
          esc(isVersion(pic) ? W.optionsAgain : W.optionsLabel) + '</label>' : '') +
        '<div class="pn-acts">' + btn(S.saving ? W.saving : W.save, 'data-pn="save-pin"' + (S.saving ? ' disabled' : ''), 'pri') +
        btn(W.cancel, 'data-pn="cancel-mark"' + (S.saving ? ' disabled' : '')) + '<span class="s12 t3">' + esc(W.cardHint) + '</span></div>' +
        (S.err ? '<div class="pn-foot s12 red" role="status">' + esc(S.err) + '</div>' : '') + '</div>';
    }
    return h + '</div><div class="pn-hint s12 t3">' + esc(add ? W.bigHint : W.bigHintView) + '</div>' + optionsStrip() + '</div>';
  }

  // under the big picture: the compare of each round a pin on this picture started
  function optionsStrip() {
    if (!optionsOn() || !S.design) return '';
    var rs = list(S.design.rounds).filter(function (r) { return r.pin && r.pin.picture === S.bigId; });
    if (!rs.length) return '';
    var h = '<div class="pn-opts"><h2 class="pn-h2" style="font-family:var(--font-heading);font-weight:var(--weight-heading)">' + esc(W.optionsHead) + '</h2>';
    rs.forEach(function (r) {
      var cmp = S.compares[r.id];
      h += '<div class="pn-round" data-round="' + esc(r.id) + '"><div class="pn-roundtop s12 t2">' + esc(W.optionsFor + r.pin.n + ': “' + r.pin.words + '”') + '</div>' +
        ((cmp && (r.state === 'ready' || r.state === 'picked')) ? App.compare.html(cmp, { compact: true }) : '<div class="note">' + esc(r.state === 'unowned' ? W.optionsUnowned : W.optionsWaiting) + '</div>') + '</div>';
    });
    return h + '</div>';
  }

  function html() {
    if (!S.loaded) return S.bad ? '<div class="pn-wrap"><div class="pn-main"><div class="note">' + esc(W.unreadable) + '</div></div></div>' : '';
    var a = S.ans;
    var empty = !list(a.pictures).length && !list(a.pins).length;
    var h = '<div class="pn-wrap"><div class="pn-main"><h1 class="pn-h1" style="font-family:var(--font-heading);font-weight:var(--weight-heading)">' + esc(W.heading) + '</h1><div class="pn-lead t2">' + esc(W.lead) + '</div>';
    if (S.bigId) {
      if (canRecord() && S.draft) h += '<div class="pn-add">' + draftHtml(S.draft) + (S.draft.status === 'failed' ? '<div class="pn-foot s12 red" role="status">' + esc(W.uploadFailed + S.draft.why) + '</div>' : '') + '</div>';
      h += bigHtml();
    } else h += addHtml(empty);
    if (empty) return h + '</div></div>';
    h += toolbar();
    var rows = shown();
    var open = rows.filter(isOpen), fin = rows.filter(function (p) { return !isOpen(p); });
    if (!rows.length) h += '<div class="note pn-none">' + esc(W.nothingMatches) + '</div>';
    if (open.length) h += '<h2 class="pn-h2" style="font-family:var(--font-heading);font-weight:var(--weight-heading)">' + esc(W.groupOpen) + ' <span class="t3">' + open.length + '</span></h2><ul class="pn-list">' + open.map(row).join('') + '</ul>';
    if (fin.length) h += '<h2 class="pn-h2" style="font-family:var(--font-heading);font-weight:var(--weight-heading)">' + esc(W.groupDone) + ' <span class="t3">' + fin.length + '</span></h2><ul class="pn-list">' + fin.map(row).join('') + '</ul>';
    if (!S.bigId) h += strip();
    return h + '</div></div>';
  }

  // ---- the new-pin card: beside the mark, inside the picture, never over the mark ----
  var CARD_GAP = 16;
  // where the card's top-left goes in a picture shown W by H pixels, for a card cw by ch: right of the mark when it fits, else
  // left of it, else below or above it; clamped to the picture
  function cardSpot(m, W, H, cw, ch) {
    var x = m.x * W, y = m.y * H, w = m.w * W, h = m.h * H;
    if (!w && !h) { x -= 12; y -= 12; w = 24; h = 24; }   // a point mark is a round mark of about 24 pixels
    function clamp(v, hi) { return Math.max(0, Math.min(v, Math.max(0, hi))); }
    var right = x + w + CARD_GAP, left = x - CARD_GAP - cw;
    if (right + cw <= W) return { left: right, top: clamp(y, H - ch) };
    if (left >= 0) return { left: left, top: clamp(y, H - ch) };
    var below = y + h + CARD_GAP;
    if (below + ch <= H) return { left: clamp(x, W - cw), top: below };
    var above = y - CARD_GAP - ch;
    return { left: clamp(x, W - cw), top: above >= 0 ? above : clamp(below, H - ch) };
  }
  function placeCard(el) {
    var card = el.querySelector ? el.querySelector('.pn-card') : null;
    if (!card || !S || !S.mark || !card.parentNode || !card.parentNode.getBoundingClientRect || !card.getBoundingClientRect) return;
    var st = card.parentNode.getBoundingClientRect(), c = card.getBoundingClientRect();
    if (!st.width || !st.height || !c.width) return;
    var spot = cardSpot(S.mark, st.width, st.height, c.width, c.height);
    card.style.left = Math.round(spot.left) + 'px';
    card.style.top = Math.round(spot.top) + 'px';
  }

  // ---- the layers: one per picture shown, kept while its element is the same one ----
  function mountLayers(el) {
    var want = {};
    function put(id, opts) {
      var holder = el.querySelector ? el.querySelector('#' + id) : null;
      if (!holder) return;
      want[id] = true;
      var have = S.layers[id];
      if (have && have.holder === holder) { have.layer.update(opts); return; }
      if (have) have.layer.destroy();
      S.layers[id] = { holder: holder, layer: App.pins.layer(holder, opts) };
    }
    if (S.ans) {
      if (S.bigId) {
        var pic = pictureById(S.bigId);
        if (pic && pic.here !== false) {
          var marks = marksOf(pinsOn(pic.id));
          if (S.mark && canRecord()) marks.push({ id: 'new', n: nextN(pic.id), x: S.mark.x, y: S.mark.y, w: S.mark.w, h: S.mark.h, words: '', state: 'open' });
          put('pn-big', {
            picture: pic, pins: marks, mode: canRecord() ? 'add' : 'view', selected: S.mark ? 'new' : S.selected,
            onAdd: onAdd, onSelect: function (id) { S.selected = id; S.mark = null; App.redraw(); }
          });
        }
      }
      shown().forEach(function (p) {
        var pic2 = pictureById(p.picture);
        if (!pic2 || pic2.here === false) return;
        put('pn-th-' + domId(p.id), { picture: pic2, pins: marksOf(pinsOn(pic2.id)), mode: 'view', selected: p.id, faint: true });
      });
    }
    Object.keys(S.layers).forEach(function (id) {
      if (!want[id]) { S.layers[id].layer.destroy(); delete S.layers[id]; }
    });
  }

  // ---- the words in the page's fields: they live in S.vals, never in the html, so a redraw does not lose a keystroke ----
  function restoreFields(el, focused) {
    if (!el.querySelectorAll) return;
    var all = el.querySelectorAll('[data-field]');
    for (var i = 0; i < all.length; i++) {
      var k = all[i].getAttribute('data-field');
      if (S.vals[k] != null && all[i].value !== S.vals[k]) all[i].value = S.vals[k];
      if (focused && focused.key === k && all[i].focus) {
        all[i].focus();
        if (all[i].setSelectionRange && focused.at != null) { try { all[i].setSelectionRange(focused.at, focused.at); } catch (e) { /* not a text field */ } }
      }
    }
  }
  function focusedField() {
    var a = typeof document !== 'undefined' ? document.activeElement : null;
    var k = a && a.getAttribute ? a.getAttribute('data-field') : null;
    return k ? { key: k, at: a.selectionStart } : null;
  }

  // ---- writes ----
  function after(mounted, f) { return function (x) { if (S === mounted) f(x); }; }

  function onAdd(box) {
    if (!S || !canRecord()) return;
    S.mark = box; S.selected = null; S.err = '';
    App.redraw();
    var ta = typeof document !== 'undefined' && document.querySelector ? document.querySelector('[data-field="words"]') : null;
    if (ta && ta.focus) ta.focus();
  }

  function take(blob) {
    if (!S || !canRecord() || !blob) return;
    if (blob.type !== 'image/png' && blob.type !== 'image/jpeg') { S.draft = { status: 'failed', why: W.notAPicture }; App.redraw(); return; }
    var mounted = S;
    S.draft = { status: 'uploading' };
    App.redraw();
    App.pins.upload(blob).then(after(mounted, function (info) {
      mounted.draft = { status: 'ready', info: info, part: '' };
      App.redraw();
    }), after(mounted, function (e) {
      mounted.draft = { status: 'failed', why: e && e.message ? e.message : W.unreached };
      App.redraw();
    }));
  }

  function openDraft() {
    var d = S && S.draft;
    if (!d || d.status !== 'ready') return;
    if (!d.part) { d.pick = true; App.redraw(); return; }   // no part picked yet: never a silent "none"
    var mounted = S;
    d.status = 'recording';
    App.redraw();
    var body = { hash: d.info.hash, ext: d.info.ext, source: 'pasted' };
    if (d.part !== NONE) body.part = d.part;
    App.post('/api/pictures/record', body).then(function (r) {
      if (S !== mounted) return null;
      if (r.status === 200 && r.body && r.body.picture) {
        mounted.draft = null;
        return read(mounted).then(function () { if (S === mounted) App.go(home() + '/' + encodeURIComponent(r.body.picture)); });
      }
      mounted.draft = { status: 'failed', why: reason(r) };
      App.redraw();
      return null;
    }, after(mounted, function () { mounted.draft = { status: 'failed', why: W.unreached }; App.redraw(); }));
  }

  function savePin() {
    var pic = pictureById(S.bigId), words = String(S.vals.words || '').trim();
    if (!pic || !S.mark || S.saving) return;
    if (!words) { S.err = W.needWords; App.redraw(); return; }
    var part = cardPart(pic);
    if (!part) { S.err = W.needPart; App.redraw(); return; }
    var mounted = S, m = S.mark;
    var body = { picture: pic.id, x: m.x, y: m.y, w: m.w, h: m.h, words: words, parts: part === NONE ? [] : [part] };
    if (optionsOn()) body.options = optionsTicked(pic);
    if (S.vals.helper) body.to = [S.vals.helper];
    var marks = marksOf(pinsOn(pic.id)).concat([{ id: 'new', n: nextN(pic.id), x: m.x, y: m.y, w: m.w, h: m.h, words: words, state: 'open' }]);
    S.saving = true; S.err = '';
    App.redraw();
    Promise.resolve().then(function () { return App.pins.drawCopy(pic, marks); }).then(function (blob) {
      return blob ? App.pins.upload(blob).then(function (i) { return i.hash; }) : null;
    }).catch(function () { return null; }).then(function (hash) {   // a drawn copy that fails never stops the pin
      if (hash) body.drawn = hash;
      return App.post('/api/pins', body);
    }).then(function (r) {
      if (S !== mounted) return null;
      mounted.saving = false;
      if (r.status === 200) {
        mounted.mark = null; mounted.vals.words = ''; mounted.vals.helper = ''; delete mounted.vals.cardPart; delete mounted.vals.options;
        if (r.body && r.body.pin && (r.body.unrouted === true || part === NONE)) mounted.unrouted[r.body.pin] = true;
        if (r.body && r.body.pin && r.body.round_error) mounted.foot[r.body.pin] = String(r.body.round_error);   // the server's own words: the pin stands, the round was not started
        return read(mounted);
      }
      mounted.err = W.notSaved + reason(r);
      App.redraw();
      return null;
    }, after(mounted, function () { mounted.saving = false; mounted.err = W.notSaved + W.unreached; App.redraw(); }));
  }

  function setState(pinId, state) {
    if (!S || S.busy[pinId] || !pinById(pinId)) return;
    var mounted = S;
    S.busy[pinId] = true; S.foot[pinId] = null;
    App.redraw();
    App.post('/api/pins/' + encodeURIComponent(pinId) + '/state', { state: state }).then(function (r) {
      if (r.status !== 200) { if (S === mounted) mounted.foot[pinId] = W.stateFailed + reason(r); return null; }
      return S === mounted ? read(mounted) : null;
    }, function () { if (S === mounted) mounted.foot[pinId] = W.stateFailed + W.unreached; }).then(function () {
      delete mounted.busy[pinId];
      if (S === mounted) App.redraw();
    });
  }

  function sendReply(pinId) {
    var words = String(S.vals['reply:' + pinId] || '').trim();
    if (!words || S.busy[pinId] || !pinById(pinId)) return;
    var mounted = S;
    S.busy[pinId] = true; S.foot[pinId] = null;
    App.redraw();
    App.post('/api/pins/' + encodeURIComponent(pinId) + '/reply', { words: words }).then(function (r) {
      if (r.status !== 200) { if (S === mounted) mounted.foot[pinId] = W.replyFailed + reason(r); return null; }
      mounted.vals['reply:' + pinId] = '';
      return S === mounted ? read(mounted) : null;
    }, function () { if (S === mounted) mounted.foot[pinId] = W.replyFailed + W.unreached; }).then(function () {
      delete mounted.busy[pinId];
      if (S === mounted) App.redraw();
    });
  }

  function pollCapture(mounted, id) {
    if (S !== mounted || !mounted.cap || mounted.cap.id !== id) return;
    App.get('/api/pins/capture/' + encodeURIComponent(id)).then(function (c) {
      if (S !== mounted || !mounted.cap || mounted.cap.id !== id) return null;
      if (c && c.state === 'done' && c.picture) {
        mounted.cap = null;
        return read(mounted).then(function () { if (S === mounted) App.go(home() + '/' + encodeURIComponent(c.picture)); });
      }
      if (c && c.state === 'failed') { mounted.cap = { state: 'failed', why: c.why || '' }; App.redraw(); return null; }
      setTimeout(function () { pollCapture(mounted, id); }, CAPTURE_EVERY_MS);
      return null;
    }, function () {
      setTimeout(function () { pollCapture(mounted, id); }, CAPTURE_EVERY_MS);   // a failed read is tried again
    });
  }
  function startCapture() {
    var address = String(S.vals.address || '').trim();
    if (!address || (S.cap && S.cap.state === 'running')) return;
    var mounted = S;
    var body = { address: address };
    if (S.vals.capturePart) body.part = S.vals.capturePart;
    S.cap = { state: 'running', id: null };
    App.redraw();
    App.post('/api/pins/capture', body).then(function (r) {
      if (S !== mounted) return;
      if (r.status === 202 && r.body && r.body.id) {
        mounted.cap = { state: 'running', id: r.body.id };
        pollCapture(mounted, r.body.id);
      } else {
        mounted.cap = { state: 'failed', why: reason(r) };
      }
      App.redraw();
    }, after(mounted, function () { mounted.cap = { state: 'failed', why: W.unreached }; App.redraw(); }));
  }

  // ---- the page's events ----
  function onClick(e) {
    if (!S) return;
    var n = e.target && e.target.closest ? e.target.closest('[data-pn]') : null;
    if (!n || n.hasAttribute('disabled')) return;
    var what = n.getAttribute('data-pn');
    if (what === 'state') setState(n.getAttribute('data-pin'), n.getAttribute('data-state'));
    else if (what === 'reply') sendReply(n.getAttribute('data-pin'));
    else if (what === 'save-pin') savePin();
    else if (what === 'cancel-mark') { S.mark = null; S.err = ''; S.vals.words = ''; delete S.vals.cardPart; delete S.vals.options; App.redraw(); }
    else if (what === 'draft-open') openDraft();
    else if (what === 'draft-drop') { S.draft = null; App.redraw(); }
    else if (what === 'capture') startCapture();
  }
  function onInput(e) {
    if (!S || !e.target || !e.target.getAttribute) return;
    var field = e.target.getAttribute('data-field');
    if (field) {   // no redraw: the page keeps what is typed
      S.vals[field] = e.target.value;
      if (field === 'words' && optionsOn() && S.vals.options === undefined && document.querySelector) {   // the box ticks itself on the look and option words until it is touched
        var box = document.querySelector('[data-pn-chk="options"]');
        if (box && !box.disabled) box.checked = OPTION_RE.test(String(e.target.value || ''));
      }
      return;
    }
    if (e.target.getAttribute('data-pn-chk') === 'options') {
      S.vals.options = typeof e.target.checked === 'boolean' ? e.target.checked : e.target.value === 'true';
      return;
    }
    var sel = e.target.getAttribute('data-pn-sel');
    if (!sel) return;
    var v = e.target.value;
    if (sel === 'filter-part') S.filter.part = v;
    else if (sel === 'filter-person') S.filter.person = v;
    else if (sel === 'draft-part') { if (S.draft) { S.draft.part = v; S.draft.pick = false; } }
    else if (sel === 'card-part') { S.vals.cardPart = v; S.err = ''; }
    else if (sel === 'capture-part') S.vals.capturePart = v;
    else if (sel === 'helper') S.vals.helper = v;
    App.redraw();
  }
  function onKey(e) {
    if (!S || !e.target || !e.target.getAttribute) return;
    var field = e.target.getAttribute('data-field');
    if (field === 'words' && e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); savePin(); }
    else if (field === 'words' && e.key === 'Escape') { S.mark = null; S.vals.words = ''; delete S.vals.cardPart; delete S.vals.options; App.redraw(); }
    else if (field && field.indexOf('reply:') === 0 && e.key === 'Enter') { e.preventDefault(); sendReply(field.slice(6)); }
    else if (field === 'address' && e.key === 'Enter') { e.preventDefault(); startCapture(); }
  }
  function inDock(e) { return !!(e && e.target && e.target.closest && e.target.closest('.td-in-wrap')); }   // the Talk dock takes its own pastes and drops
  function onPaste(e) {
    if (!S || inDock(e)) return;
    var blob = App.pins.imageFrom(e);
    if (!blob) return;   // text pastes are the field's own
    e.preventDefault();
    take(blob);
  }
  function onDragOver(e) {
    if (S && canRecord() && e.dataTransfer && e.preventDefault) e.preventDefault();   // lets the drop happen
  }
  function onDrop(e) {
    if (!S || inDock(e)) return;
    var blob = App.pins.imageFrom(e);
    if (e.preventDefault) e.preventDefault();
    if (blob) take(blob);
  }

  var listeners = null, off = null;
  function param(ctx) { return ctx && ctx.params && ctx.params[0] ? ctx.params[0] : null; }

  var def = {
    built: true, nav: 'pins',
    topbar: function (ctx) {
      var id = param(ctx), pic = id && S ? pictureById(id) : null;
      return '<div class="crumb"><span>' + esc(W.heading) + '</span>' + (id ? '<span class="sep">›</span><span>' + esc(pic ? titleOf(pic) : '') + '</span>' : '') +
        '</div><span class="grow"></span>';
    },
    mount: function (el, ctx) {
      S = fresh();
      S.bigId = param(ctx);
      listeners = [['click', onClick], ['input', onInput], ['keydown', onKey], ['paste', onPaste], ['dragover', onDragOver], ['drop', onDrop]];
      listeners.forEach(function (l) { document.addEventListener(l[0], l[1]); });
      off = App.compare ? App.compare.onPicked(function () { if (S) readDesign(S); }) : null;
      poll(S);
    },
    draw: function (el, ctx) {
      if (!S) return;
      var id = param(ctx);
      if (id !== S.bigId) { S.bigId = id; S.mark = null; S.selected = null; S.err = ''; S.vals.words = ''; delete S.vals.cardPart; delete S.vals.options; readDesign(S); }
      if (optionsOn()) App.compare.attach(el);
      var h = html();
      var changed = el._html !== h;
      var focused = changed ? focusedField() : null;
      U.setHtml(el, h);
      if (changed) restoreFields(el, focused);
      mountLayers(el);
      placeCard(el);
    },
    unmount: function () {
      (listeners || []).forEach(function (l) { document.removeEventListener(l[0], l[1]); });
      listeners = null;
      if (off) off();
      off = null;
      if (S) Object.keys(S.layers).forEach(function (k) { S.layers[k].layer.destroy(); });
      S = null;
    },
    // the plain functions, so tests can call them
    state: function () { return S; },
    take: take, onAdd: onAdd, paste: onPaste, drop: onDrop, cardSpot: cardSpot
  };
  App.screen('pins', def);
})();
