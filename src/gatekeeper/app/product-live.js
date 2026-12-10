// The live frame (docs/product-live.md): shows the team's running product inside the Product screen's drawn frame, only while
// the switches `product_live` and `product_drawn` are on. `mount(holder, ctx)` answers false when it showed nothing (then the
// drawn frame is drawn as before). A classic script that registers with window.App.
(function () {
  'use strict';

  window.App.productLive = {
    mount: function (holder, ctx) { return false; }
  };
})();
