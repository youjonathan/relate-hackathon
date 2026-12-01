// The new screen's file (docs/app-screens.md): registers the screen as not built; the frame shows
// "This screen is not built yet." for it.
(function () {
  'use strict';
  App.screen('new', {
    built: false, nav: 'notes',
    topbar: function () { return '<div class="crumb"><span>Notes</span><span class="sep">›</span><span>New change</span></div><span class="grow"></span>'; }
  });
})();
