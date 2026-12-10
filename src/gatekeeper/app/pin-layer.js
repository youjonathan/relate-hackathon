// The pin layer (docs/pins.md, "The JS API"): a picture with its numbered pins drawn over it, and the click or drag that
// makes a new pin. This file is a stand-in until the layer is built: `layer` draws the picture alone, `upload` and
// `drawCopy` answer a rejected or empty promise, `imageFrom` finds no image and `url` names the picture's file.
// Class names start with pl2-. A classic script that adds `pins` to window.App.
(function () {
  'use strict';

  var HASH = /^[0-9a-f]{64}$/;

  // the address of a picture's file: `picture` is `{hash, ext}` (a record of `GET /api/pins`)
  function url(picture) {
    return picture && HASH.test(picture.hash || '') && (picture.ext === 'png' || picture.ext === 'jpg')
      ? '/api/pictures/' + picture.hash + '.' + picture.ext : '';
  }

  // draws `opts.picture` into `el` (just the <img> here) and returns `{update(opts), destroy()}`
  function layer(el, opts) {
    var o = opts || {};
    var src = url(o.picture);
    el.innerHTML = '<div class="pl2-wrap">' + (src ? '<img class="pl2-img" alt="" src="' + src + '">' : '') + '</div>';
    return {
      update: function (next) { o = next || o; },
      destroy: function () { el.innerHTML = ''; }
    };
  }

  // sends a PNG or JPEG blob to `POST /api/pictures`; resolves `{hash, ext, width, height}`
  function upload(blob) { return Promise.reject(new Error('not built yet')); }

  // the image a paste or drop event carries, as a Blob, or null
  function imageFrom(event) { return null; }

  // draws every pin's numbered mark on a copy of the picture; resolves a PNG Blob, or null
  function drawCopy(picture, pins) { return Promise.resolve(null); }

  window.App.pins = { layer: layer, upload: upload, imageFrom: imageFrom, drawCopy: drawCopy, url: url };
})();
