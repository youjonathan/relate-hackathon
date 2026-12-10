// The Pins screen (#/pins), shown only while the switch `pins` is on: the team's pictures and the pins on them
// (docs/pins.md). A stand-in that draws a heading until the screen is built. Every text is set through esc.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  // stand-in words (picks page)
  var W = {
    heading: 'Pins'
  };

  var def = {
    built: true, nav: 'pins',
    topbar: function () { return '<div class="crumb"><span>' + esc(W.heading) + '</span></div><span class="grow"></span>'; },
    mount: function () {},
    draw: function (el) { U.setHtml(el, '<div class="pn-wrap"><div class="pn-main"><h1 class="pn-h1">' + esc(W.heading) + '</h1></div></div>'); },
    unmount: function () {}
  };
  App.screen('pins', def);
})();
