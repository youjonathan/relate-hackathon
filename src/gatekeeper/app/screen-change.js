// The change screen's file (docs/app-screens.md): registers the screen as not built; the frame shows
// "This screen is not built yet." for it.
(function () {
  'use strict';
  App.screen('change', {
    built: false, nav: 'product',
    topbar: function () { return '<div class="crumb"><span>Product</span><span class="sep">›</span><span>How it got here</span></div><span class="grow"></span>' + App.util.topRight('Search'); }
  });
})();
