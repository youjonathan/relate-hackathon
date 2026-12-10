// The product drawn (docs/product-drawing.md): the Product screen's 50/50 split, the text on the left and a drawing of the
// product on the right, shown only while the switch `product_drawn` is on. Piece "screen" fills this in. Until it does,
// `draw` answers false, which tells screen-product.js to draw the screen as it always does. A classic script that registers
// with window.App.
(function () {
  'use strict';

  window.App.productDrawn = {
    // draws the split into `el` from the page's `ctx`; false when it did not draw (screen-product.js then draws as usual)
    draw: function (el, ctx) { return false; }
  };
})();
