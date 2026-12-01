// The notes screen's file (docs/app-screens.md): registers the screen as not built; the frame shows
// "This screen is not built yet." for it.
(function () {
  'use strict';
  App.screen('notes', {
    built: false, nav: 'notes',
    topbar: function () { return '<div class="crumb"><span>Notes</span></div><span class="grow"></span>' + App.util.topRight('Search'); }
  });
})();
