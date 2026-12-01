// The product screen's file (docs/app-screens.md): registers the screen as not built; the frame shows
// "This screen is not built yet." for it.
(function () {
  'use strict';
  App.screen('product', {
    built: false, nav: 'product',
    topbar: function () { return '<div class="crumb"><span>Product</span></div><span class="grow"></span>' + App.util.topRight('Search'); }
  });
})();
