// The pin layer (docs/pins.md, "The JS API"): a picture with its numbered pins drawn over it, and the click or drag that
// makes a new pin. `layer` draws into an element it is given; marks sit at fractions of the picture, so they hold at any
// size. `upload`, `imageFrom`, `drawCopy` and `url` are the plain helpers the Pins screen, Talk and the Demo screen share.
// No inline handlers (the page's script policy): every listener is added with addEventListener. Class names start with pl2-.
// A classic script that adds `pins` to window.App.
(function () {
  'use strict';

  var HASH = /^[0-9a-f]{64}$/;
  var DRAG_PX = 4;   // a press that moves more than this many pixels is a box, not a point
  var MARK_COLOUR = { open: '#FF7A73', heard: '#F2BE5C', done: '#6DD6A2', wont: '#8A93A8' };   // the app's stop, attn and go colours

  // the address of a picture's file: `picture` is `{hash, ext}` (a record of `GET /api/pins`)
  function url(picture) {
    return picture && HASH.test(picture.hash || '') && (picture.ext === 'png' || picture.ext === 'jpg')
      ? '/api/pictures/' + picture.hash + '.' + picture.ext : '';
  }

  function esc(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function num(v) { v = Number(v); return isFinite(v) ? v : 0; }
  function pct(f) { return Math.round(num(f) * 10000) / 100 + '%'; }   // a fraction as a percentage with two places
  function clamp(f) { return Math.max(0, Math.min(1, f)); }
  function round4(f) { return Math.round(f * 10000) / 10000; }
  function stateOf(p) { return MARK_COLOUR[p.state] ? p.state : 'open'; }

  // the marks as html: a round numbered mark for a point (w = h = 0), an outline with a number tag above its top-left corner
  // for a box (nothing inside it is covered). `faint` draws every mark but the selected one pale (a row's small picture)
  function marksHtml(pins, selected, faint) {
    var h = '';
    (pins || []).forEach(function (p) {
      var box = num(p.w) > 0 || num(p.h) > 0;
      var cls = 'pl2-mark ' + (box ? 'pl2-box' : 'pl2-pt') + ' pl2-s-' + stateOf(p) + (p.id === selected ? ' pl2-sel' : (faint ? ' pl2-faint' : '')) +
        (box && num(p.y) < 0.06 ? ' pl2-tag-low' : '');
      var pos = 'left:' + pct(p.x) + ';top:' + pct(p.y) + (box ? ';width:' + pct(p.w) + ';height:' + pct(p.h) : '');
      h += '<button type="button" class="' + cls + '" data-pin="' + esc(p.id) + '" style="' + pos + '" title="' +
        esc(p.words || '') + '"><span class="pl2-n">' + esc(p.n) + '</span></button>';
    });
    return h;
  }

  // draws `opts.picture` and its pins into `el` and returns `{update(opts), destroy()}`
  function layer(el, opts) {
    var o = opts || {};
    var shell = null, shownSrc = null, shownKey = null;
    var drag = null;   // { x, y } client position of the press while it is down (only in add mode)
    var listeners = [];

    function on(target, type, fn) { target.addEventListener(type, fn); listeners.push([target, type, fn]); }
    function rect() { return el.getBoundingClientRect ? el.getBoundingClientRect() : { left: 0, top: 0, width: 0, height: 0 }; }
    function at(e) {   // a pointer's place as fractions of the picture
      var r = rect();
      if (!r.width || !r.height) return null;
      return { x: clamp((e.clientX - r.left) / r.width), y: clamp((e.clientY - r.top) / r.height) };
    }
    function rubber() { return el.querySelector ? el.querySelector('.pl2-rubber') : null; }
    function rubberTo(a, b) {
      var r = rubber();
      if (!r) return;
      if (!a) { r.style.display = 'none'; return; }
      r.style.display = 'block';
      r.style.left = pct(Math.min(a.x, b.x)); r.style.top = pct(Math.min(a.y, b.y));
      r.style.width = pct(Math.abs(a.x - b.x)); r.style.height = pct(Math.abs(a.y - b.y));
    }

    function draw() {
      var src = url(o.picture);
      var key = JSON.stringify([src, o.mode || 'view', o.selected || null, !!o.faint, o.pins || []]);
      if (key === shownKey) return;
      shownKey = key;
      var add = o.mode === 'add';
      el.className = String(el.className || '').replace(/\s*\bpl2-(wrap|add)\b/g, '') + ' pl2-wrap' + (add ? ' pl2-add' : '');
      if (src !== shownSrc || !shell) {
        el.innerHTML = (src ? '<img class="pl2-img" alt="" draggable="false" src="' + esc(src) + '">' : '') +
          '<div class="pl2-marks"></div><div class="pl2-rubber"></div>';
        shownSrc = src;
        shell = el.querySelector ? el.querySelector('.pl2-marks') : null;
      }
      var html = marksHtml(o.pins, o.selected, o.faint);
      if (shell) shell.innerHTML = html;
      else el.innerHTML = (src ? '<img class="pl2-img" alt="" src="' + esc(src) + '">' : '') + '<div class="pl2-marks">' + html + '</div>';
    }

    on(el, 'click', function (e) {
      var n = e.target && e.target.closest ? e.target.closest('[data-pin]') : null;
      if (n && o.onSelect) o.onSelect(n.getAttribute('data-pin'));
    });
    function move(e) {
      if (!drag) return;
      var b = at(e);
      if (b && Math.max(Math.abs(e.clientX - drag.cx), Math.abs(e.clientY - drag.cy)) > DRAG_PX) rubberTo(drag.a, b);
    }
    function release(e) {   // the press ends: a point, or a box when it moved beyond a few pixels
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', release);
      if (!drag) return;
      var d = drag, b = at(e);
      drag = null;
      rubberTo(null);
      if (!b || o.mode !== 'add' || !o.onAdd) return;
      if (Math.max(Math.abs(e.clientX - d.cx), Math.abs(e.clientY - d.cy)) > DRAG_PX) {
        var x = Math.min(d.a.x, b.x), y = Math.min(d.a.y, b.y);
        o.onAdd({ x: round4(x), y: round4(y), w: round4(Math.abs(d.a.x - b.x)), h: round4(Math.abs(d.a.y - b.y)) });
      } else {
        o.onAdd({ x: round4(d.a.x), y: round4(d.a.y), w: 0, h: 0 });
      }
    }
    on(el, 'pointerdown', function (e) {
      if (o.mode !== 'add' || (e.button && e.button !== 0)) return;
      if (e.target && e.target.closest && e.target.closest('[data-pin]')) return;   // a press on a mark selects it
      var a = at(e);
      if (!a) return;
      drag = { cx: e.clientX, cy: e.clientY, a: a };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', release);
      if (e.preventDefault) e.preventDefault();
    });

    draw();
    return {
      update: function (next) { if (next) o = next; draw(); },
      destroy: function () {
        listeners.forEach(function (l) { l[0].removeEventListener(l[1], l[2]); });
        listeners = [];
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', release);
        drag = null;
        el.innerHTML = '';
      }
    };
  }

  // sends a PNG or JPEG blob to `POST /api/pictures`; resolves `{hash, ext, width, height}`, rejects with the server's reason
  function upload(blob) {
    return fetch('/api/pictures', {
      method: 'POST', cache: 'no-store', headers: { 'Content-Type': blob && blob.type }, body: blob
    }).then(function (r) {
      return r.text().then(function (t) {
        var body = null;
        try { body = JSON.parse(t); } catch (e) { /* not JSON */ }
        if (r.ok && body && body.hash) return body;
        throw new Error(body && body.reason ? String(body.reason) : 'The server answered ' + r.status + '.');
      });
    });
  }

  function isImage(t) { return t === 'image/png' || t === 'image/jpeg'; }

  // the image a paste or drop event carries, as a Blob (a File), or null
  function imageFrom(event) {
    var i, f;
    var items = event && event.clipboardData && event.clipboardData.items;
    for (i = 0; items && i < items.length; i++) {
      if (items[i].kind === 'file' && isImage(items[i].type)) { f = items[i].getAsFile(); if (f) return f; }
    }
    var files = (event && event.dataTransfer && event.dataTransfer.files) || (event && event.clipboardData && event.clipboardData.files);
    for (i = 0; files && i < files.length; i++) {
      if (isImage(files[i].type)) return files[i];
    }
    return null;
  }

  // draws one mark on a canvas: a numbered disc for a point, an outlined box (empty inside) with a number disc above its
  // top-left corner for a box
  function drawMark(c, p, W, H) {
    var colour = MARK_COLOUR[stateOf(p)];
    var r = Math.max(14, Math.round(Math.min(W, H) * 0.022));
    var x = num(p.x) * W, y = num(p.y) * H, w = num(p.w) * W, h = num(p.h) * H;
    var box = w > 0 || h > 0;
    var cx = box ? Math.max(r + 3, x + r) : x, cy = box ? Math.max(r + 3, y - r - 3) : y;
    c.lineJoin = 'round';
    if (box) {
      c.lineWidth = Math.max(3, r * 0.3);
      c.strokeStyle = '#FFFFFF'; c.strokeRect(x - 1.5, y - 1.5, w + 3, h + 3);
      c.lineWidth = Math.max(2, r * 0.2);
      c.strokeStyle = colour; c.strokeRect(x, y, w, h);
    }
    c.beginPath(); c.arc(cx, cy, r + 2.5, 0, Math.PI * 2); c.fillStyle = '#FFFFFF'; c.fill();
    c.beginPath(); c.arc(cx, cy, r, 0, Math.PI * 2); c.fillStyle = colour; c.fill();
    c.fillStyle = '#070B15'; c.textAlign = 'center'; c.textBaseline = 'middle';
    c.font = '700 ' + Math.round(r * 1.1) + 'px system-ui, sans-serif';
    c.fillText(String(p.n), cx, cy + 1);
  }

  // draws every pin's numbered mark on a copy of the picture; resolves a PNG Blob, or null (no canvas, or it failed)
  function drawCopy(picture, pins) {
    return new Promise(function (resolve) {
      var src = url(picture);
      if (!src || typeof document === 'undefined' || !document.createElement || typeof Image === 'undefined') { resolve(null); return; }
      var canvas = document.createElement('canvas');
      if (!canvas || !canvas.getContext || !canvas.toBlob) { resolve(null); return; }
      var img = new Image();
      img.onload = function () {
        try {
          var W = img.naturalWidth || Number(picture.width) || 0, H = img.naturalHeight || Number(picture.height) || 0;
          if (!W || !H) { resolve(null); return; }
          canvas.width = W; canvas.height = H;
          var c = canvas.getContext('2d');
          if (!c) { resolve(null); return; }
          c.drawImage(img, 0, 0, W, H);
          (pins || []).forEach(function (p) { drawMark(c, p, W, H); });
          canvas.toBlob(function (b) { resolve(b || null); }, 'image/png');
        } catch (e) { resolve(null); }
      };
      img.onerror = function () { resolve(null); };
      img.src = src;
    });
  }

  window.App.pins = { layer: layer, upload: upload, imageFrom: imageFrom, drawCopy: drawCopy, url: url };
})();
