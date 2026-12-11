// How the laptops are connected (docs/app-screens.md, "How the laptops connect"): one line with the way the copies travel and each
// laptop's last swap, from GET /api/connection. A classic script; the AI helpers screen asks for its html() when it draws and calls
// mount() and unmount() when it comes and goes. A failed read keeps the last answer and shows nothing new.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;
  var EVERY = 30000;
  var watching = null;

  // stand-in words (picks page): each line a person sees in this block, until the owner picks the wording.
  var WORDS = {
    notYet: 'not swapped yet',
    here: 'this laptop',
    just: 'just now'
  };

  function ago(iso) {
    var t = Date.parse(iso);
    if (isNaN(t)) return WORDS.notYet;
    var min = Math.floor((Date.now() - t) / 60000);
    if (min < 1) return 'last swapped ' + WORDS.just;
    if (min < 60) return 'last swapped ' + min + (min === 1 ? ' minute' : ' minutes') + ' ago';
    var hours = Math.floor(min / 60);
    if (hours < 48) return 'last swapped ' + hours + (hours === 1 ? ' hour' : ' hours') + ' ago';
    var days = Math.floor(hours / 24);
    return 'last swapped ' + days + ' days ago';
  }

  function html() {
    var a = watching ? watching.w.last() : null;
    if (!a || typeof a.words !== 'string' || !a.words) return '';
    var here = U.thisLaptop();
    var out = '<div class="cn-block"><div class="cn-words">' + esc(a.words) + '</div>';
    (Array.isArray(a.laptops) ? a.laptops : []).forEach(function (l) {
      if (!l || typeof l.copy !== 'string') return;
      out += '<div class="cn-row"><span class="cn-name">' + esc(l.copy) + (here && l.copy === here ? ' <span class="cn-here">(' + WORDS.here + ')</span>' : '') +
        '</span><span class="cn-when">' + esc(l.last_swap ? ago(l.last_swap) : WORDS.notYet) + '</span></div>';
    });
    if (typeof a.problem === 'string' && a.problem) out += '<div class="cn-problem">' + esc(a.problem) + '</div>';   // the remote refused the records (share.py connection)
    if (typeof a.speed === 'string' && a.speed) out += '<div class="cn-speed">' + esc(a.speed) + '</div>';   // only when the measured figure is filled in (share.py MEASURED_SECONDS)
    return out + '</div>';
  }

  function mount() {
    unmount();
    watching = { w: App.watch('/api/connection', EVERY, null) };
  }
  function unmount() {
    if (watching) watching.w.stop();
    watching = null;
  }

  App.connection = { html: html, mount: mount, unmount: unmount };
})();
