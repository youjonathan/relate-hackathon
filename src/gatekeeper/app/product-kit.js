// The product kit (docs/product-drawing.md): the hand-made frames (phone, browser window, Mac window, terminal, diagram, ...)
// and the renderer that turns a block tree into a real-looking screen inside one of them. The tree comes from a model, so
// nothing in it is ever markup: every text is set with textContent, unknown block types and keys are ignored, and every size
// is capped. A block with a `part` is one region element (class pk-region, attribute data-part); regions take the amber, accent,
// dropped and pending looks from `parts`, and a tag is placed in free space beside each lit region (placeTags, a pure function).
// A classic script: it registers window.App.productKit when App exists, and also loads on its own (the gallery page, node tests).
(function (root) {
  'use strict';

  var NS = 'http://www.w3.org/2000/svg';
  var TYPES = ['group', 'chat_thread', 'keyboard', 'chip_row', 'list', 'card', 'toolbar', 'form', 'map_tile', 'image', 'text', 'nav_bar', 'sidebar', 'prompt_line'];
  var CAPS = { text: 400, item: 160, items: 24, children: 24, depth: 6, part: 80, blocks: 120 };

  // ---- the frames: one drawn once each, at a fixed size; the renderer scales the frame to its holder ----
  // family tells blocks how to look: touch (phone, tablet), pointer (windows), terminal, diagram
  var FRAMES = [
    { name: 'phone', label: 'iPhone', w: 424, h: 896, family: 'touch' },   // stand-in words (picks page)
    { name: 'android', label: 'Android phone', w: 428, h: 940, family: 'touch' },   // stand-in words (picks page)
    { name: 'tablet', label: 'Tablet', w: 868, h: 1228, family: 'touch' },   // stand-in words (picks page)
    { name: 'browser', label: 'Browser window', w: 1040, h: 700, family: 'pointer' },   // stand-in words (picks page)
    { name: 'desktop', label: 'Mac window', w: 960, h: 640, family: 'pointer' },   // stand-in words (picks page)
    { name: 'windows', label: 'Windows window', w: 960, h: 640, family: 'pointer' },   // stand-in words (picks page)
    { name: 'terminal', label: 'Terminal', w: 840, h: 520, family: 'terminal' },   // stand-in words (picks page)
    { name: 'diagram', label: 'Diagram', w: 900, h: 600, family: 'diagram' }   // stand-in words (picks page)
  ];
  var PENDING_WORD = { 'being-drawn': 'being drawn', 'not-placed': 'not placed yet' };   // stand-in words (picks page)
  var NO_ONE = 'no one yet';   // stand-in words (picks page)

  function frameDef(name) {
    for (var i = 0; i < FRAMES.length; i++) if (FRAMES[i].name === name) return FRAMES[i];
    return FRAMES[0];
  }

  // ---- small helpers ----
  function el(tag, cls, text, parent) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null && text !== '') e.textContent = String(text);
    if (parent) parent.appendChild(e);
    return e;
  }
  function addClass(e, c) {
    if (e.classList) e.classList.add(c); else e.className = (e.className ? e.className + ' ' : '') + c;
  }
  function px(e, props) { for (var k in props) e.style[k] = typeof props[k] === 'number' ? props[k] + 'px' : props[k]; return e; }
  function str(v, n) { return typeof v === 'string' ? v.slice(0, n) : ''; }

  // line icons, drawn from fixed path strings (never from the tree)
  var ICON = {
    chevL: ['M15 5l-7 7 7 7'], chevR: ['M9 5l7 7-7 7'], plus: ['M12 5v14M5 12h14'], kebab: ['M12 5v.01M12 12v.01M12 19v.01'],
    shift: ['M12 4.5 3.5 13.2H8V19h8v-5.8h4.5z'], del: ['M9 5.5h11.2a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H9L2.8 12z', 'M12.6 9.4l5 5.2M17.6 9.4l-5 5.2'],
    globe: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z', 'M3.2 12h17.6M12 3c3.4 3.4 3.4 14.6 0 18M12 3c-3.4 3.4-3.4 14.6 0 18'],
    mic: ['M9.2 3.5h5.6v9.3a2.8 2.8 0 0 1-5.6 0z', 'M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18.2V21'],
    smile: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z', 'M8 14.2c1 1.6 2.4 2.4 4 2.4s3-.8 4-2.4', 'M9 9.6v.6M15 9.6v.6'],
    video: ['M3.5 7.5h11a1.5 1.5 0 0 1 1.5 1.5v6a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 2 15V9a1.5 1.5 0 0 1 1.5-1.5z', 'M16 11.2l5.5-3v7.6l-5.5-3z'],
    lock: ['M7 11V8a5 5 0 0 1 10 0v3', 'M6 11h12v9H6z'], reload: ['M19.6 12a7.6 7.6 0 1 1-2.4-5.5', 'M19.8 4.6v4.6h-4.6'],
    search: ['M11 4.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z', 'M16 16l4.5 4.5'],
    wifi: ['M2.2 9.2a14.6 14.6 0 0 1 19.6 0', 'M5.6 12.6a9.8 9.8 0 0 1 12.8 0', 'M9 16a5 5 0 0 1 6 0', 'M12 19.4v.01'],
    share: ['M12 15V4M8 7.5l4-4 4 4', 'M6 11H5a1 1 0 0 0-1 1v7a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-7a1 1 0 0 0-1-1h-1'],
    close: ['M6 6l12 12M18 6L6 18'], min: ['M5 12h14'], box: ['M6 6h12v12H6z'],
    folder: ['M3.5 6.5a1 1 0 0 1 1-1h4l2 2.2h9a1 1 0 0 1 1 1v8.8a1 1 0 0 1-1 1h-15a1 1 0 0 1-1-1z'],
    pin: ['M12 21s7-6.2 7-11.2A7 7 0 0 0 5 9.8C5 14.8 12 21 12 21z', 'M12 7.6a2.4 2.4 0 1 0 0 4.8 2.4 2.4 0 0 0 0-4.8z']
  };
  function icon(name, size, cls, sw) {
    var s = document.createElementNS(NS, 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('width', size); s.setAttribute('height', size);
    s.setAttribute('fill', 'none'); s.setAttribute('stroke', 'currentColor'); s.setAttribute('stroke-width', sw || 1.8);
    s.setAttribute('stroke-linecap', 'round'); s.setAttribute('stroke-linejoin', 'round');
    if (cls) s.setAttribute('class', cls);
    (ICON[name] || []).forEach(function (d) { var p = document.createElementNS(NS, 'path'); p.setAttribute('d', d); s.appendChild(p); });
    return s;
  }

  // ---- the tree: copied into a clean shape, so only known types and keys survive and sizes are capped ----
  function clean(b, depth, budget) {
    if (!b || typeof b !== 'object' || Array.isArray(b) || depth > CAPS.depth || budget.n >= CAPS.blocks) return null;
    if (TYPES.indexOf(b.type) < 0) return null;
    budget.n++;
    var o = { type: b.type, text: str(b.text, CAPS.text), items: [], children: [] };
    if (typeof b.part === 'string' && b.part) o.part = b.part.slice(0, CAPS.part);
    if (Array.isArray(b.items)) b.items.slice(0, CAPS.items).forEach(function (s) { if (typeof s === 'string') o.items.push(s.slice(0, CAPS.item)); });
    if (Array.isArray(b.children)) b.children.slice(0, CAPS.children).forEach(function (c) { var k = clean(c, depth + 1, budget); if (k) o.children.push(k); });
    return o;
  }

  // ---- placeTags: the pure placement of the tags (units are whatever the rects are in) ----
  // items:  [{id, region:{x,y,w,h}, frame?:{x,y,w,h}, w, h}]   `region` is the part's own box, `frame` the outermost lit region
  //         it sits in (a tag sits above or below the frame, in line with its own region); w and h are the tag's size
  // atoms:  [{x,y,w,h}]   the boxes of the content a tag must never cover (bubbles, keys, chips, fields, lines)
  // bounds: {x,y,w,h}     the box every tag stays inside (the frame's screen)
  // item.avoid: [{x,y,w,h}]  the boxes of the other blocks (cards, lists, the keyboard, the chat) that tag must never cover either;
  //         the boxes of the blocks the tag's own region sits in or holds are left out by the caller
  // Each tag tries above, then below, then beside (right, then left); within a side it tries in line with the region's start,
  // in line with its end, then next to the tags already placed, so two tags that want one gap sit side by side.
  // Answers [{id, x, y, w, h, side}] in the same order; a tag with no free place is {id, w, h, gap: true, side: 'gap'}: the
  // caller opens a strip before the region (it lays the tags between blocks) and places again.
  function overlap(a, b, slack) {
    var s = slack || 0;
    return a.x < b.x + b.w + s && b.x < a.x + a.w + s && a.y < b.y + b.h + s && b.y < a.y + a.h + s;
  }
  function placeTags(items, atoms, bounds, gap) {
    var g = gap == null ? 4 : gap, placed = [], out = [];
    items.forEach(function (it) {
      var r = it.region, f = it.frame || it.region, w = it.w, h = it.h, found = null, avoid = it.avoid || [];
      function free(c) {
        if (c.x < bounds.x || c.y < bounds.y || c.x + c.w > bounds.x + bounds.w || c.y + c.h > bounds.y + bounds.h) return false;
        for (var i = 0; i < atoms.length; i++) if (overlap(c, atoms[i], 0)) return false;
        for (var k = 0; k < avoid.length; k++) if (overlap(c, avoid[k], 0)) return false;
        for (var j = 0; j < placed.length; j++) if (overlap(c, placed[j], 2)) return false;
        return true;
      }
      function tryAll(list, side) {
        for (var i = 0; i < list.length && !found; i++) {
          var c = { x: list[i][0], y: list[i][1], w: w, h: h };
          if (free(c)) found = { id: it.id, x: c.x, y: c.y, w: w, h: h, side: side };
        }
      }
      function row(y, side) {
        var xs = [r.x, r.x + r.w - w];
        placed.forEach(function (p) { xs.push(p.x + p.w + g, p.x - g - w); });
        tryAll(xs.map(function (x) { return [x, y]; }), side);
      }
      function col(x, side) {
        var ys = [r.y, r.y + r.h - h];
        placed.forEach(function (p) { ys.push(p.y + p.h + g, p.y - g - h); });
        tryAll(ys.map(function (y) { return [x, y]; }), side);
      }
      row(f.y - g - h, 'above');
      if (!found) row(f.y + f.h + g, 'below');
      if (!found) col(f.x + f.w + g, 'right');
      if (!found) col(f.x - g - w, 'left');
      if (found) { placed.push(found); out.push(found); } else out.push({ id: it.id, w: w, h: h, gap: true, side: 'gap' });
    });
    return out;
  }

  // fitThread: a chat thread that has to give up room drops whole oldest rows from the top, as Messages scrolls, and never clips one.
  // rows [{h, before}] top to bottom (h the row's height, before the space above it), room the height the thread may fill, pad its own
  // vertical padding. Answers how many rows to hide from the top: the fewest that make the rest fit; the newest row is always kept.
  function fitThread(rows, room, pad) {
    var total = pad || 0, drop = 0, i;
    for (i = 0; i < rows.length; i++) total += rows[i].h + rows[i].before;
    while (drop < rows.length - 1 && total > room) { total -= rows[drop].h + rows[drop].before; drop++; }
    return drop;
  }

  // outsideSpot: the last resort when a tag has no free spot on the screen and no strip may be opened: a spot clear of the screen
  // (never over content), at the screen's edge nearest the region and inside `stage` when one fits there, else just past the stage's
  // edge. `placed` are the tags already placed. Always answers.
  function outsideSpot(it, bounds, stage, placed) {
    var r = it.region, g = 4, c = [], i, k;
    var cx = r.x + r.w / 2, cy = r.y + r.h / 2;
    var ty = Math.max(0, Math.min(cy - it.h / 2, stage.h - it.h)), tx = Math.max(0, Math.min(cx - it.w / 2, stage.w - it.w));
    c.push({ x: bounds.x + bounds.w + g, y: ty, side: 'out-right' }, { x: bounds.x - g - it.w, y: ty, side: 'out-left' },
           { x: tx, y: bounds.y + bounds.h + g, side: 'out-below' }, { x: tx, y: bounds.y - g - it.h, side: 'out-above' });
    function clear(o) {
      var box = { x: o.x, y: o.y, w: it.w, h: it.h };
      if (overlap(box, bounds, 0)) return false;
      for (k = 0; k < placed.length; k++) if (overlap(box, placed[k], 2)) return false;
      return true;
    }
    function inStage(o) { return o.x >= 0 && o.y >= 0 && o.x + it.w <= stage.w && o.y + it.h <= stage.h; }
    for (i = 0; i < c.length; i++) if (inStage(c[i]) && clear(c[i])) return { id: it.id, x: c[i].x, y: c[i].y, w: it.w, h: it.h, side: c[i].side };
    var y = ty;
    for (var n = 0; n < 40; n++, y += it.h + g) {   // past the stage's right edge, below the tags already there
      var o = { x: Math.max(stage.w, bounds.x + bounds.w) + g, y: y, side: 'out-right' };
      if (clear(o)) return { id: it.id, x: o.x, y: o.y, w: it.w, h: it.h, side: o.side };
    }
    return { id: it.id, x: stage.w + g, y: 0, w: it.w, h: it.h, side: 'out-right' };
  }

  // nearestFree: when no strip may be opened (it would push content out of the frame), the closest free spot of the tag's size to its
  // region: scanned on a grid inside `bounds`, clear of every atom and every tag in `placed`. Null when the frame has none.
  function nearestFree(it, atoms, bounds, placed, step) {
    var st = step || 4, best = null, bd = Infinity, r = it.region, cx = r.x + r.w / 2, cy = r.y + r.h / 2, avoid = it.avoid || [];
    for (var y = bounds.y + 2; y + it.h <= bounds.y + bounds.h - 2; y += st) {
      for (var x = bounds.x + 2; x + it.w <= bounds.x + bounds.w - 2; x += st) {
        var c = { x: x, y: y, w: it.w, h: it.h }, ok = true, i;
        for (i = 0; ok && i < atoms.length; i++) if (overlap(c, atoms[i], 0)) ok = false;
        for (i = 0; ok && i < avoid.length; i++) if (overlap(c, avoid[i], 0)) ok = false;
        for (i = 0; ok && i < placed.length; i++) if (overlap(c, placed[i], 2)) ok = false;
        if (!ok) continue;
        var d = Math.pow(x + it.w / 2 - cx, 2) + Math.pow(y + it.h / 2 - cy, 2);
        if (d < bd) { bd = d; best = { id: it.id, x: x, y: y, w: it.w, h: it.h, side: 'near' }; }
      }
    }
    return best;
  }

  // ---- the blocks ----
  // ctx: {fam, frame (name), parts {id -> {title,state,builder}}, regions {id -> element}, screen, main, side, titleEl, hasChat, pending []}
  function mark(e, b, ctx) {   // makes a block's element a region when it carries a part
    addClass(e, 'pk-b'); addClass(e, 'pk-t-' + b.type);
    if (b.part) {
      addClass(e, 'pk-region'); e.setAttribute('data-part', b.part); e.setAttribute('tabindex', '0'); e.setAttribute('role', 'button');
      if (!ctx.regions[b.part]) ctx.regions[b.part] = e;
      var p = ctx.parts[b.part];
      if (p) {
        e.setAttribute('aria-label', p.title);
        if (p.state === 'unowned') addClass(e, 'pk-s-unowned');
        else if (p.state === 'dropped') addClass(e, 'pk-s-dropped');
        else if (PENDING_WORD[p.state]) { addClass(e, 'pk-s-pending'); e.setAttribute('data-word', PENDING_WORD[p.state]); }
      }
    }
    return e;
  }
  function atom(e) { addClass(e, 'pk-atom'); return e; }

  function kids(b, ctx, into) { b.children.forEach(function (c) { var k = build(c, ctx); if (k) into.appendChild(k); }); }

  var BUILD = {};

  BUILD.group = function (b, ctx) {
    var e = mark(el('div', 'pk-group' + (ctx.fam === 'pointer' && b.children.length > 1 && b.children.every(function (c) { return c.type !== 'text' && c.type !== 'chat_thread'; }) ? ' pk-row' : '')), b, ctx);
    if (b.text) atom(el('div', 'pk-cap', b.text, e));
    kids(b, ctx, e);
    return e;
  };

  BUILD.text = function (b, ctx) {
    var e = mark(el('div', 'pk-text'), b, ctx);
    atom(el('div', 'pk-line', b.text, e));
    b.items.forEach(function (s) { atom(el('div', 'pk-line', s, e)); });
    kids(b, ctx, e);
    return e;
  };

  BUILD.nav_bar = function (b, ctx) {
    if (ctx.fam === 'terminal' || ctx.frame === 'desktop' || ctx.frame === 'windows') {   // the frame's own title bar takes the words
      if (ctx.titleEl) {
        if (b.text) ctx.titleText.textContent = b.text;
        mark(ctx.titleEl, b, ctx);
      }
      return null;
    }
    var e = mark(el('div', 'pk-nav'), b, ctx);
    if (ctx.fam === 'touch') {
      var back = el('div', 'pk-nav-l', '', e);
      back.appendChild(icon('chevL', 22, 'pk-nav-chev', 2.4));
      if (b.items[0]) atom(el('span', 'pk-nav-badge', b.items[0], back));
      var mid = el('div', 'pk-nav-mid', '', e);
      if (ctx.hasChat) atom(el('div', 'pk-nav-av', (b.text || '?').charAt(0).toUpperCase(), mid));
      atom(el('div', 'pk-nav-title', b.text, mid));
      var r = el('div', 'pk-nav-r', '', e);
      if (ctx.hasChat) r.appendChild(icon('video', 25, 'pk-nav-ico', 1.7)); else if (b.items[1]) atom(el('span', 'pk-nav-act', b.items[1], r));
    } else {   // a site header: name at the left, links, a button at the right
      atom(el('div', 'pk-site-name', b.text, e));
      var links = el('div', 'pk-site-links', '', e);
      b.items.forEach(function (s, i) { atom(el('span', 'pk-site-link' + (i === 0 ? ' pk-on' : ''), s, links)); });
    }
    return e;
  };

  BUILD.chat_thread = function (b, ctx) {
    var e = mark(el('div', 'pk-chat'), b, ctx);
    var scroll = el('div', 'pk-chat-scroll', '', e);
    var thread = el('div', 'pk-chat-thread', '', scroll);
    var who = ctx.fam === 'touch';
    var lastSent = null, prev = null;
    var seq = b.items.map(function (s, i) {   // items alternate, received first; "> " forces sent, "< " received, "# " is a time line
      var m = /^([<>#]) /.exec(s);
      if (m && m[1] === '#') return { stamp: s.slice(2) };
      return { text: m ? s.slice(2) : s, sent: m ? m[1] === '>' : i % 2 === 1 };
    });
    seq.forEach(function (m, i) {
      if (m.stamp != null) { atom(el('div', 'pk-stamp', m.stamp, thread)); prev = null; return; }
      var nxt = seq[i + 1];
      var tail = !(nxt && nxt.stamp == null && nxt.sent === m.sent);
      var row = el('div', 'pk-msg ' + (m.sent ? 'pk-out' : 'pk-in') + (tail ? ' pk-tail' : '') + (prev && prev.sent === m.sent ? ' pk-run' : ''), '', thread);
      if (!who) { atom(el('div', 'pk-av', m.sent ? 'Y' : 'T', row)); var body = el('div', 'pk-msg-body', '', row); atom(el('div', 'pk-bubble', m.text, body)); }
      else atom(el('div', 'pk-bubble', m.text, row));
      if (m.sent) lastSent = row;
      prev = m;
    });
    if (who && lastSent && seq.length && seq[seq.length - 1].sent) atom(el('div', 'pk-delivered', 'Delivered', thread));   // stand-in words (picks page)
    if (b.text) {   // the composer: a plus, the field with its hint, a mic
      var c = el('div', 'pk-composer', '', e);
      var plus = el('div', 'pk-composer-plus', '', c); plus.appendChild(icon('plus', 20, '', 2.2)); atom(plus);
      var field = atom(el('div', 'pk-composer-field', '', c));
      el('span', 'pk-composer-hint', b.text, field); field.appendChild(icon('mic', 18, 'pk-composer-mic', 1.8));
    }
    kids(b, ctx, e);
    return e;
  };

  BUILD.chip_row = function (b, ctx) {
    var e = mark(el('div', 'pk-chips'), b, ctx);
    b.items.forEach(function (s) { atom(el('div', 'pk-chip', s, e)); });
    b.children.forEach(function (c) {
      if (c.type === 'text') {   // a text child is one chip, and may be a region of its own
        var chip = mark(atom(el('div', 'pk-chip', c.text || c.items[0] || '', e)), c, ctx);
        addClass(chip, 'pk-chip-region');
      } else { var k = build(c, ctx); if (k) e.appendChild(k); }
    });
    return e;
  };

  var ROWS = [['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p'], ['a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l'], ['z', 'x', 'c', 'v', 'b', 'n', 'm']];
  BUILD.keyboard = function (b, ctx) {
    if (ctx.fam !== 'touch') return null;
    var e = mark(el('div', 'pk-kb'), b, ctx);
    function key(parent, label, cls) { return atom(el('div', 'pk-key' + (cls ? ' ' + cls : ''), label, parent)); }
    var r1 = el('div', 'pk-kr', '', e); ROWS[0].forEach(function (k) { key(r1, k); });
    var r2 = el('div', 'pk-kr pk-kr2', '', e); ROWS[1].forEach(function (k) { key(r2, k); });
    var r3 = el('div', 'pk-kr pk-kr3', '', e);
    key(r3, '', 'pk-sp pk-shift').appendChild(icon('shift', 20, '', 1.9));
    var mid = el('div', 'pk-kmid', '', r3); ROWS[2].forEach(function (k) { key(mid, k); });
    key(r3, '', 'pk-sp pk-del').appendChild(icon('del', 24, '', 1.7));
    var r4 = el('div', 'pk-kr pk-kr4', '', e);
    key(r4, '123', 'pk-sp pk-k123'); key(r4, 'space', 'pk-space'); key(r4, 'return', 'pk-sp pk-ret');   // stand-in words (picks page)
    var bar = el('div', 'pk-kbar', '', e);
    bar.appendChild(icon('smile', 25, 'pk-kbar-ico', 1.6)); bar.appendChild(icon('mic', 25, 'pk-kbar-ico', 1.6));
    return e;
  };

  BUILD.list = function (b, ctx) {
    var e = mark(el('div', 'pk-list'), b, ctx);
    if (b.text) atom(el('div', 'pk-cap', b.text, e));
    var box = el('div', 'pk-list-box', '', e);
    b.items.forEach(function (s, i) {
      var row = atom(el('div', 'pk-li', '', box));
      if (ctx.fam === 'terminal') { el('span', 'pk-li-t', s, row); return; }
      if (ctx.fam === 'pointer') row.appendChild(icon('folder', 17, 'pk-li-ico', 1.6));
      el('span', 'pk-li-t', s, row);
      if (ctx.fam === 'touch') row.appendChild(icon('chevR', 15, 'pk-li-chev', 2.4));
    });
    kids(b, ctx, e);
    return e;
  };

  BUILD.card = function (b, ctx) {
    var e = mark(el('div', 'pk-card'), b, ctx);
    if (b.text) atom(el('div', 'pk-card-t', b.text, e));
    b.items.forEach(function (s) { atom(el('div', 'pk-card-l', s, e)); });
    kids(b, ctx, e);
    return e;
  };

  BUILD.toolbar = function (b, ctx) {
    var e = mark(el('div', 'pk-toolbar' + (ctx.fam === 'touch' ? ' pk-tabs' : '')), b, ctx);
    b.items.forEach(function (s, i) {
      var t = atom(el('div', 'pk-tool' + (i === 0 ? ' pk-on' : ''), '', e));
      if (ctx.fam === 'touch') el('i', 'pk-tool-dot', '', t);
      el('span', '', s, t);
    });
    kids(b, ctx, e);
    return e;
  };

  BUILD.form = function (b, ctx) {
    var e = mark(el('div', 'pk-form'), b, ctx);
    if (b.text) atom(el('div', 'pk-form-h', b.text, e));
    b.items.forEach(function (s) {
      var m = /^\[(.+)\]$/.exec(s);
      if (m) { atom(el('div', 'pk-btn', m[1], e)); return; }   // "[Save]" is the form's main button
      var f = el('div', 'pk-field', '', e);
      el('div', 'pk-field-l', s, f); atom(el('div', 'pk-field-i', '', f));
    });
    kids(b, ctx, e);
    return e;
  };

  BUILD.map_tile = function (b, ctx) {
    var e = mark(el('div', 'pk-map'), b, ctx);
    atom(el('div', 'pk-map-art', '', e)).appendChild(icon('pin', 30, 'pk-map-pin', 1.8));
    if (b.text) atom(el('div', 'pk-map-cap', b.text, e));
    return e;
  };

  BUILD.image = function (b, ctx) {
    var e = mark(el('div', 'pk-img'), b, ctx);
    var art = atom(el('div', 'pk-img-art', '', e));
    el('i', 'pk-img-sun', '', art); el('i', 'pk-img-hill pk-h1', '', art); el('i', 'pk-img-hill pk-h2', '', art);
    if (b.text) atom(el('div', 'pk-img-cap', b.text, e));
    return e;
  };

  BUILD.sidebar = function (b, ctx) {
    if (ctx.fam !== 'pointer' || !ctx.side) return null;
    var e = mark(el('div', 'pk-sidebar'), b, ctx);
    if (b.text) atom(el('div', 'pk-cap', b.text, e));
    b.items.forEach(function (s, i) { atom(el('div', 'pk-side-i' + (i === 0 ? ' pk-on' : ''), '', e)).appendChild(icon('folder', 16, 'pk-side-ico', 1.6)); e.lastChild.appendChild(el('span', '', s)); });
    kids(b, ctx, e);
    ctx.side.appendChild(e);
    addClass(ctx.sideWrap, 'pk-has-side');
    return null;
  };

  BUILD.prompt_line = function (b, ctx) {
    var e = mark(el('div', 'pk-prompt'), b, ctx);
    var line = atom(el('div', 'pk-pl', '', e));
    el('span', 'pk-pl-sign', '$ ', line); el('span', 'pk-pl-cmd', b.text, line);
    if (ctx.fam === 'terminal') el('span', 'pk-caret', '', line);
    b.items.forEach(function (s) { atom(el('div', 'pk-pl-out', s, e)); });
    kids(b, ctx, e);
    return e;
  };

  function build(b, ctx) {
    var f = BUILD[b.type];
    return f ? f(b, ctx) : null;
  }

  // ---- the frames' chrome ----
  function dots(parent) {
    var d = el('div', 'pk-dots', '', parent);
    el('i', 'pk-dot pk-d1', '', d); el('i', 'pk-dot pk-d2', '', d); el('i', 'pk-dot pk-d3', '', d);
    return d;
  }
  function statusBar(parent, android) {
    var s = el('div', 'pk-status', '', parent);
    el('div', 'pk-time', android ? '9:41' : '9:41', s);
    var r = el('div', 'pk-status-r', '', s);
    var sig = el('div', 'pk-signal', '', r);
    for (var i = 1; i <= 4; i++) el('i', 'pk-sig pk-sig' + i, '', sig);
    r.appendChild(icon('wifi', 20, 'pk-wifi', 2.1));
    var bat = el('div', 'pk-batt', '', r); el('i', 'pk-batt-fill', '', bat);
    return s;
  }

  var CHROME = {};
  CHROME.touch = function (def, ctx) {
    var name = def.name, tab = name === 'tablet', and = name === 'android';
    var body = el('div', 'pk-device pk-' + name);
    el('i', 'pk-btn-a', '', body); el('i', 'pk-btn-v1', '', body); el('i', 'pk-btn-v2', '', body); el('i', 'pk-btn-p', '', body);
    var bezel = el('div', 'pk-bezel', '', body);
    var screen = el('div', 'pk-screen', '', bezel);
    statusBar(screen, and);
    el('i', 'pk-island', '', screen);
    ctx.screen = screen;
    el('i', 'pk-home', '', screen);
    return body;
  };
  CHROME.pointer = function (def, ctx) {
    var name = def.name;
    var win = el('div', 'pk-window pk-' + name);
    var bar = el('div', 'pk-titlebar', '', win);
    if (name === 'windows') {
      var wt = el('div', 'pk-wtitle', '', bar); ctx.titleText = el('span', '', '', wt); ctx.titleEl = bar;
      var wc = el('div', 'pk-wctl', '', bar);
      wc.appendChild(icon('min', 14, '', 1.4)); wc.appendChild(icon('box', 12, '', 1.4)); wc.appendChild(icon('close', 14, '', 1.4));
    } else if (name === 'browser') {
      var strip = el('div', 'pk-tabstrip', '', bar); dots(strip);
      var tab = el('div', 'pk-tab', '', strip); ctx.titleText = el('span', 'pk-tab-t', '', tab); ctx.titleEl = tab;
      tab.appendChild(icon('close', 12, 'pk-tab-x', 1.8));
      strip.appendChild(icon('plus', 16, 'pk-newtab', 1.8));
      var tb = el('div', 'pk-toolrow', '', win);
      tb.appendChild(icon('chevL', 20, 'pk-nv', 2)); tb.appendChild(icon('chevR', 20, 'pk-nv pk-dim', 2)); tb.appendChild(icon('reload', 17, 'pk-nv', 1.9));
      var addr = el('div', 'pk-addr', '', tb); addr.appendChild(icon('lock', 13, 'pk-addr-ico', 2)); ctx.addrText = el('span', '', '', addr);
      tb.appendChild(icon('share', 17, 'pk-nv', 1.8)); tb.appendChild(icon('kebab', 18, 'pk-nv', 2.2));
    } else {
      dots(bar); ctx.titleText = el('div', 'pk-ttitle', '', bar); ctx.titleEl = bar;
    }
    var wrap = el('div', 'pk-win-body', '', win);
    var side = el('div', 'pk-side', '', wrap);
    ctx.side = side; ctx.sideWrap = wrap;
    ctx.screen = el('div', 'pk-screen pk-view', '', wrap);
    return win;
  };
  CHROME.terminal = function (def, ctx) {
    var win = el('div', 'pk-window pk-terminal');
    var bar = el('div', 'pk-titlebar', '', win); dots(bar);
    ctx.titleText = el('div', 'pk-ttitle', '', bar); ctx.titleEl = bar;
    ctx.screen = el('div', 'pk-screen pk-term', '', win);
    return win;
  };

  // the diagram: the top-level part blocks as labelled boxes, joined by lines; other block types are left out
  function topParts(b, out) {   // the first part blocks met going down, not entering a part
    b.children.forEach(function (c) {
      if (c.part) out.push(c); else if (c.type === 'group') topParts(c, out);
    });
    return out;
  }
  function diagram(def, ctx, tree) {
    var win = el('div', 'pk-diagram');
    var root = tree || { type: 'group', text: '', items: [], children: [] };
    var nodes = root.part ? [root] : topParts(root, []);
    var title = !root.part && root.text ? root.text : '';
    if (title) el('div', 'pk-dg-title', title, win);
    var n = nodes.length, cols = n <= 3 ? Math.max(n, 1) : (n === 4 ? 2 : 3), rows = Math.ceil(n / cols) || 1;
    var cw = n <= 3 ? 256 : 300, gx = n <= 3 ? 70 : 110, gy = 78, top = title ? 96 : 56;
    var rh = [];   // each row is as tall as its tallest box
    var boxes = nodes.map(function (nd) { return nd; });
    var heights = boxes.map(function (nd) { return 96 + Math.min(nd.children.filter(function (c) { return c.part || c.text; }).length, 4) * 30; });
    for (var r = 0; r < rows; r++) rh.push(Math.max.apply(null, heights.slice(r * cols, r * cols + cols).concat([96])));
    var totalW = cols * cw + (cols - 1) * gx;
    var left = Math.round((def.w - totalW) / 2);
    var ys = [], y = top;
    for (var q = 0; q < rows; q++) { ys.push(y); y += rh[q] + gy; }
    var pos = nodes.map(function (nd, i) {
      var rr = Math.floor(i / cols), cc = i % cols;
      if (rr % 2 === 1) cc = cols - 1 - cc;   // snake: the line from one box to the next stays short
      return { x: left + cc * (cw + gx), y: ys[rr], w: cw, h: rh[rr] };
    });
    var lines = document.createElementNS(NS, 'svg');
    lines.setAttribute('class', 'pk-dg-lines'); lines.setAttribute('width', def.w); lines.setAttribute('height', def.h);
    lines.setAttribute('viewBox', '0 0 ' + def.w + ' ' + def.h);
    var defs = document.createElementNS(NS, 'defs'), mk = document.createElementNS(NS, 'marker');
    mk.setAttribute('id', 'pk-arrow'); mk.setAttribute('viewBox', '0 0 10 10'); mk.setAttribute('refX', '8'); mk.setAttribute('refY', '5');
    mk.setAttribute('markerWidth', '7'); mk.setAttribute('markerHeight', '7'); mk.setAttribute('orient', 'auto-start-reverse');
    var ap = document.createElementNS(NS, 'path'); ap.setAttribute('d', 'M1 1.5L8.5 5 1 8.5'); ap.setAttribute('fill', 'none'); ap.setAttribute('stroke', 'currentColor'); ap.setAttribute('stroke-width', '1.6'); ap.setAttribute('stroke-linecap', 'round'); ap.setAttribute('stroke-linejoin', 'round');
    mk.appendChild(ap); defs.appendChild(mk); lines.appendChild(defs);
    win.appendChild(lines);
    for (var i = 0; i + 1 < pos.length; i++) {
      var a = pos[i], c = pos[i + 1], d;
      if (a.y === c.y) {   // same row: straight across
        var ltr = c.x > a.x, y1 = a.y + a.h / 2;
        d = 'M' + (ltr ? a.x + a.w + 4 : a.x - 4) + ' ' + y1 + 'H' + (ltr ? c.x - 6 : c.x + c.w + 6);
      } else {   // next row: down from the box's bottom, across, down into the next
        var x1 = a.x + a.w / 2, x2 = c.x + c.w / 2, ym = a.y + a.h + gy / 2;
        d = 'M' + x1 + ' ' + (a.y + a.h + 4) + 'V' + ym + 'H' + x2 + 'V' + (c.y - 6);
      }
      var path = document.createElementNS(NS, 'path');
      path.setAttribute('d', d); path.setAttribute('class', 'pk-dg-line'); path.setAttribute('marker-end', 'url(#pk-arrow)');
      lines.appendChild(path);
    }
    nodes.forEach(function (nd, i) {
      var p = pos[i], info = ctx.parts[nd.part] || null;
      var box = mark(el('div', 'pk-dg-box'), nd, ctx);
      px(box, { left: p.x, top: p.y, width: p.w, height: p.h });
      atom(el('div', 'pk-dg-name', (info && info.title) || nd.text || nd.part, box));
      if (nd.text && info && info.title && nd.text !== info.title) atom(el('div', 'pk-dg-note', nd.text, box));
      nd.children.forEach(function (c) {
        if (!(c.part || c.text)) return;
        var cinfo = c.part && ctx.parts[c.part];
        var s = mark(atom(el('div', 'pk-dg-sub', (cinfo && cinfo.title) || c.text || c.part, box)), c, ctx);
        addClass(s, 'pk-dg-subregion');
      });
      win.appendChild(box);
    });
    ctx.screen = win;
    return win;
  }

  // ---- render ----
  function partsMap(list) {
    var m = {};
    (Array.isArray(list) ? list : []).forEach(function (p) {
      if (p && typeof p.id === 'string') m[p.id] = { id: p.id, title: str(p.title, 80) || p.id, state: str(p.state, 20), builder: str(p.builder, 80) };
    });
    return m;
  }
  function hasType(b, t) { return b.type === t || b.children.some(function (c) { return hasType(c, t); }); }
  function isIn(e, anc) { for (var n = e; n; n = n.parentNode) if (n === anc) return true; return false; }

  // where a region's tag hangs: the outermost region it sits in, lifted to a child of a column (the screen, or a column group), so a strip
  // opened before it lies between blocks
  function isColumn(n) { var c = ' ' + (n.className || '') + ' '; return c.indexOf(' pk-screen ') >= 0 || (c.indexOf(' pk-group ') >= 0 && c.indexOf(' pk-row ') < 0); }
  function anchorOf(e) {
    var a = e;
    for (var n = e.parentNode; n && n.getAttribute; n = n.parentNode) if (n.getAttribute('data-part') != null) a = n;
    for (var c = a; c.parentNode && c.parentNode.getAttribute; c = c.parentNode) if (c.parentNode.getAttribute('data-frame') != null || isColumn(c.parentNode)) return isColumn(c.parentNode) ? c : a;
    return a;
  }

  function render(holder, opts) {
    var h = { _holder: holder, _opts: null, _stage: null };
    var root = null, scale = 1, ro = null, raf = null, listeners = [];
    var regions = {};
    addClass(holder, 'pk-holder');

    function relRect(e, o) {
      var r = e.getBoundingClientRect();
      return { x: r.left - o.left, y: r.top - o.top, w: r.width, h: r.height };
    }

    function layout() {   // fits the frame to the holder and sets the tags
      if (!root) return;
      var def = h._def, hw = holder.clientWidth || 0, hh = holder.clientHeight || 0;
      var s = 1;
      if (hw > 0) s = hh > 0 ? Math.min(hw / def.w, hh / def.h) : hw / def.w;
      scale = Math.min(Math.max(s, 0.05), 1.4);
      px(root, { width: Math.round(def.w * scale), height: Math.round(def.h * scale) });
      h._stage.style.transform = 'scale(' + scale + ')';
      placeAll();
    }

    function over() { var sc = h._screen; return (sc.scrollHeight || 0) - (sc.clientHeight || 0); }
    function dropStrips() {
      Array.prototype.slice.call(h._stage.querySelectorAll ? h._stage.querySelectorAll('.pk-gapstrip') : []).forEach(function (s) { s.parentNode.removeChild(s); });
    }
    function fitChats() {   // a chat thread that has lost room (a strip, a placeholder) hides its oldest rows whole, never clips one
      var scrolls = h._stage.querySelectorAll ? h._stage.querySelectorAll('.pk-chat-scroll') : [];
      var win = root.ownerDocument && root.ownerDocument.defaultView;
      var style = function (e) { return win && win.getComputedStyle ? win.getComputedStyle(e) : null; };
      Array.prototype.slice.call(scrolls).forEach(function (sc) {
        var thread = sc.firstChild;
        if (!thread) return;
        var rows = Array.prototype.slice.call(thread.children);
        rows.forEach(function (r) { r.style.display = ''; });
        if (!sc.clientHeight) return;
        var ts = style(thread), pad = ts ? (parseFloat(ts.paddingTop) || 0) + (parseFloat(ts.paddingBottom) || 0) : 0;
        var info = rows.map(function (r) { var cs = style(r); return { h: r.offsetHeight, before: cs ? parseFloat(cs.marginTop) || 0 : 0 }; });
        var drop = fitThread(info, sc.clientHeight, pad);
        for (var i = 0; i < drop; i++) rows[i].style.display = 'none';
      });
    }
    function placeAll() {
      var o = h._opts, tagsEl = h._tags;
      while (tagsEl.firstChild) tagsEl.removeChild(tagsEl.firstChild);
      Array.prototype.slice.call(h._stage.querySelectorAll ? h._stage.querySelectorAll('.pk-gapstrip') : []).forEach(function (s) { s.parentNode.removeChild(s); });
      fitChats();
      if (!o.tags) return;
      var rr = root.getBoundingClientRect();
      if (!rr || !rr.width) return;
      var lit = [];
      Object.keys(regions).forEach(function (id) {
        var p = h._parts[id];
        if (!p) return;
        if (p.state === 'unowned' || (o.selected === id && p.state !== 'dropped' && !PENDING_WORD[p.state])) lit.push(id);
      });
      lit.sort(function (a, b) { return (o.selected === a ? -1 : 0) - (o.selected === b ? -1 : 0); });   // the selected one first
      if (!lit.length) return;
      var made = {}, over0 = over(), noGap = false;
      for (var pass = 0; pass < 3; pass++) {
        while (tagsEl.firstChild) tagsEl.removeChild(tagsEl.firstChild);
        var tagEls = {}, items = [];
        lit.forEach(function (id) {
          var p = h._parts[id], unowned = p.state === 'unowned';
          var text = unowned ? p.title + ' · ' + NO_ONE : (p.builder ? p.title + ' · ' + p.builder : p.title);
          var t = el('div', 'pk-tag ' + (unowned ? 'pk-tag-unowned' : 'pk-tag-sel'), text, tagsEl);
          t.setAttribute('data-for', id);
          tagEls[id] = t;
        });
        fitChats();
        var sr = h._screen.getBoundingClientRect();
        var bounds = { x: sr.left - rr.left, y: sr.top - rr.top, w: sr.width, h: sr.height };
        var atoms = [];
        Array.prototype.slice.call(h._stage.querySelectorAll('.pk-atom')).forEach(function (a) { atoms.push(relRect(a, rr)); });
        var blocks = Array.prototype.slice.call(h._stage.querySelectorAll('.pk-b')).filter(function (b) { return !/(^| )pk-t-group( |$)/.test(b.className || ''); });
        lit.forEach(function (id) {
          var e = regions[id], anchor = anchorOf(e), own = relRect(e, rr), outer = relRect(anchor, rr);
          // the other blocks' boxes: not the ones the part sits in (a tag may hang inside them) nor its own and what is inside it
          var avoid = blocks.filter(function (b) { return !isIn(anchor, b) && !isIn(b, anchor) && !isIn(e, b) && !isIn(b, e); }).map(function (b) { return relRect(b, rr); });
          items.push({ id: id, region: own, frame: outer, avoid: avoid, w: tagEls[id].offsetWidth || 120, h: tagEls[id].offsetHeight || 20 });
        });
        var res = placeTags(items, atoms, bounds, 6), open = false, placedNow = res.filter(function (r) { return !r.gap; });
        res.forEach(function (r) {
          if (r.gap && noGap) {   // a strip would push content out of the frame: the nearest free spot instead
            var it = items.filter(function (x) { return x.id === r.id; })[0];
            var f = nearestFree(it, atoms, bounds, placedNow, 4) || outsideSpot(it, bounds, { w: rr.width, h: rr.height }, placedNow);
            placedNow.push({ x: f.x, y: f.y, w: it.w, h: it.h });
            px(tagEls[r.id], { left: Math.round(f.x), top: Math.round(f.y) });
            tagEls[r.id].setAttribute('data-side', f.side);
          } else if (r.gap) {
            open = true;
            var anchor = anchorOf(regions[r.id]), parent;
            parent = anchor.parentNode;
            if (!parent || made[lit.indexOf(r.id)] || (anchor.previousSibling && /pk-gapstrip/.test(anchor.previousSibling.className || ''))) return;
            var strip = el('div', 'pk-gapstrip');
            px(strip, { height: Math.ceil((r.h + 12) / scale) });
            parent.insertBefore(strip, anchor);
            made[lit.indexOf(r.id)] = true;
          } else {
            var t = tagEls[r.id];
            px(t, { left: Math.round(r.x), top: Math.round(r.y) });
            t.setAttribute('data-side', r.side);
          }
        });
        if (!open) break;
        if (over() > over0 + 1) { dropStrips(); made = {}; noGap = true; }   // the strips pushed content out: open none
      }
      if (h._stage.querySelectorAll && h._stage.querySelectorAll('.pk-gapstrip').length) fitChats();   // a strip opened by the last pass takes room from a chat thread
    }

    function build_(o) {
      var tree = clean(o.tree, 0, { n: 0 });
      var def = frameDef(o.frame);
      h._def = def; h._opts = { frame: def.name, tree: o.tree, parts: o.parts, selected: o.selected == null ? null : o.selected, onSelect: o.onSelect, tags: o.tags !== false };
      h._parts = partsMap(o.parts);
      regions = {}; h.regions = regions;
      while (holder.firstChild) holder.removeChild(holder.firstChild);
      root = el('div', 'pk-root pk-f-' + def.name + ' pk-fam-' + def.family, '', holder);
      root.setAttribute('data-frame', def.name);
      if (h._opts.selected != null) addClass(root, 'pk-has-sel');
      var stage = el('div', 'pk-stage', '', root);
      px(stage, { width: def.w, height: def.h });
      var ctx = { fam: def.family, frame: def.name, parts: h._parts, regions: regions, hasChat: tree ? hasType(tree, 'chat_thread') : false, screen: null, side: null };
      var outer = def.family === 'diagram' ? diagram(def, ctx, tree) : CHROME[def.family](def, ctx);
      stage.appendChild(outer);
      h._stage = stage; h._screen = ctx.screen;
      if (ctx.addrText) ctx.addrText.textContent = 'app.example.test';
      if (ctx.titleText && !ctx.titleText.textContent) ctx.titleText.textContent = def.family === 'terminal' ? 'terminal' : (def.name === 'browser' ? 'App' : 'Untitled');   // stand-in words (picks page)
      if (def.family !== 'diagram' && tree) {
        var top = tree.type === 'group' && !tree.part ? tree.children : [tree];
        var wrapper = ctx.screen;
        if (def.family === 'pointer') ctx.sideWrap.setAttribute('data-has-side', '');
        top.forEach(function (c) { var k = build(c, ctx); if (k) wrapper.appendChild(k); });
      }
      var carets = ctx.screen.querySelectorAll ? ctx.screen.querySelectorAll('.pk-caret') : [];   // one cursor in a terminal: the last prompt's
      for (var ci = 0; ci + 1 < carets.length; ci++) carets[ci].parentNode.removeChild(carets[ci]);
      // parts waiting to be drawn or placed, with no block of their own, get a quiet dashed placeholder
      var waiting = Object.keys(h._parts).filter(function (id) { return PENDING_WORD[h._parts[id].state] && !regions[id]; });
      if (waiting.length && def.family !== 'diagram') {
        // in the frame's content area, in the flow before the bottom chrome (a phone's keyboard or tab bar, with the home bar under it),
        // so it never sits over the home bar, the keyboard or any other block
        var pend = el('div', 'pk-pending', '');
        var bottom = null;
        Array.prototype.slice.call(ctx.screen.children).forEach(function (c) { if (!bottom && /(^| )pk-(kb|tabs)( |$)/.test(c.className || '')) bottom = c; });
        if (bottom) ctx.screen.insertBefore(pend, bottom);
        else { ctx.screen.appendChild(pend); addClass(pend, 'pk-pending-end'); }
        waiting.forEach(function (id) {
          var p = h._parts[id];
          var b = el('div', 'pk-b pk-t-pending pk-region pk-s-pending', '', pend);
          b.setAttribute('data-part', id); b.setAttribute('data-word', PENDING_WORD[p.state]); b.setAttribute('tabindex', '0'); b.setAttribute('role', 'button');
          atom(el('div', 'pk-pending-t', p.title, b));
          regions[id] = b;
        });
      }
      // the selected part lights; the others dim (the amber and the dropped ones keep their own look)
      var sel = h._opts.selected;
      Object.keys(regions).forEach(function (id) {
        var e = regions[id], p = h._parts[id], st = p && p.state;
        if (sel === id) addClass(e, 'pk-sel');
        else if (sel != null && regions[sel] && !isIn(regions[sel], e) && !isIn(e, regions[sel]) && st !== 'unowned' && st !== 'dropped' && !PENDING_WORD[st]) addClass(e, 'pk-dim');
      });
      h._tags = el('div', 'pk-tags', '', root);
      wire(root);
      layout();
    }

    function pick(e) {
      for (var n = e && e.target; n; n = n.parentNode) {
        if (n.getAttribute && n.getAttribute('data-part') != null) return n.getAttribute('data-part');
        if (n === root) break;
      }
      return null;
    }
    function wire(r) {
      function onClick(e) { var id = pick(e); if (id != null && typeof h._opts.onSelect === 'function') h._opts.onSelect(id); }
      function onKey(e) { if (e.key === 'Enter' || e.key === ' ') { var id = pick(e); if (id != null) { if (e.preventDefault) e.preventDefault(); if (typeof h._opts.onSelect === 'function') h._opts.onSelect(id); } } }
      r.addEventListener('click', onClick); r.addEventListener('keydown', onKey);
    }

    function later() {
      if (raf != null) return;
      var f = root && root.ownerDocument && root.ownerDocument.defaultView;
      var run = function () { raf = null; layout(); };
      raf = (f && f.requestAnimationFrame) ? f.requestAnimationFrame(run) : setTimeout(run, 16);
    }

    h.update = function (o) { build_(o || h._opts); return h; };
    h.destroy = function () {
      if (ro && ro.disconnect) ro.disconnect();
      while (holder.firstChild) holder.removeChild(holder.firstChild);
      root = null; regions = {};
    };
    h.regionRect = function (id) { var e = regions[id]; return e ? e.getBoundingClientRect() : null; };

    build_(opts || {});
    var W = typeof window !== 'undefined' ? window : null;
    if (W && W.ResizeObserver) { ro = new W.ResizeObserver(later); ro.observe(holder); }
    if (typeof document !== 'undefined' && document.fonts && document.fonts.ready) document.fonts.ready.then(function () { if (root) layout(); });
    return h;
  }

  var kit = { FRAMES: FRAMES, TYPES: TYPES, render: render, placeTags: placeTags, fitThread: fitThread, nearestFree: nearestFree, outsideSpot: outsideSpot, clean: function (t) { return clean(t, 0, { n: 0 }); } };
  if (typeof module !== 'undefined' && module.exports) module.exports = kit;
  if (root && typeof root === 'object') {
    root.App = root.App || {};
    root.App.productKit = kit;
  }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
