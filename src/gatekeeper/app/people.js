// A person's colour (docs/research-shelf.md, "People's colours"): one of eight, worked out from the name alone, so every laptop
// and the server give the same person the same colour. `App.personColour(name)` is the index 0 to 7 (FNV-1a over the
// lowercased name's UTF-8 bytes, mod 8); `App.personSwatch(name)` is the CSS colour `var(--person-N)`, and
// `App.personTint(name)` its soft tint `var(--person-N-tint)` (both in people.css). A classic script; under node it is
// `module.exports`.
(function (root) {
  'use strict';
  var COUNT = 8;
  function bytes(s) {
    if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(s);
    var out = [], u = unescape(encodeURIComponent(s));
    for (var i = 0; i < u.length; i++) out.push(u.charCodeAt(i));
    return out;
  }
  function personColour(name) {
    var h = 0x811c9dc5, b = bytes(String(name == null ? '' : name).trim().toLowerCase());
    for (var i = 0; i < b.length; i++) { h ^= b[i]; h = Math.imul(h, 0x01000193) >>> 0; }
    return h % COUNT;
  }
  function personSwatch(name) { return 'var(--person-' + personColour(name) + ')'; }
  function personTint(name) { return 'var(--person-' + personColour(name) + '-tint)'; }
  var People = { COUNT: COUNT, personColour: personColour, personSwatch: personSwatch, personTint: personTint };
  var App = root.App || (root.App = {});
  App.personColour = personColour; App.personSwatch = personSwatch; App.personTint = personTint;
  if (typeof module !== 'undefined' && module.exports) module.exports = People;
})(typeof window !== 'undefined' ? window : globalThis);
