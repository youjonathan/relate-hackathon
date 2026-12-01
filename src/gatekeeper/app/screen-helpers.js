// The helpers screen's file (docs/app-screens.md): registers the screen as not built; the frame shows
// "This screen is not built yet." for it.
(function () {
  'use strict';
  App.screen('helpers', {
    built: false, nav: 'helpers',
    topbar: function () { return '<div class="crumb"><span>AI helpers</span></div><span class="grow"></span>' + App.util.topRight('Find a helper'); }
  });
})();
