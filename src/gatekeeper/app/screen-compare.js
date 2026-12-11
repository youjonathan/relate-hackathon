// The compare screen (#/compare/<round id>), known only while the switches `pins` and `pins_options` are both on: one design
// round's versions side by side, wide (docs/pins.md). Reads GET /api/design/<round id> and draws its `compare` through
// App.compare. It reads again every few seconds and after a pick. No side bar row: a round opens from Talk, from a
// version's "Open side by side" and from the Pins screen. Every text from the server is set through esc, never as markup.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var esc = App.util.esc;
  var EVERY_MS = 5000;   // the round is read again this often while the screen is shown

  // stand-in words (picks page)
  var W = {
    heading: 'Options for ',
    aPicture: 'a picture',
    back: 'All pins',
    crumb: 'Options',
    missing: 'There is no such round here.',
    unreadable: 'The round could not be read just now.'
  };

  var S = null;   // the shown screen's state; null when it is not shown

  function read(mounted) {
    return App.get('/api/design/' + encodeURIComponent(mounted.id)).then(function (a) {
      if (S !== mounted) return;
      mounted.ans = a; mounted.state = 'ok';
      App.redraw();
    }, function (e) {
      if (S !== mounted) return;
      if (/answered 404/.test(String(e && e.message))) { mounted.ans = null; mounted.state = 'missing'; }
      else if (mounted.state !== 'ok') mounted.state = 'bad';   // later failures keep the last good answer
      App.redraw();
    });
  }
  function poll(mounted) {
    read(mounted).then(function () {
      if (S === mounted) setTimeout(function () { poll(mounted); }, EVERY_MS);
    });
  }

  function titleOf(ans) {
    return (ans && ans.compare && ans.compare.title) || W.aPicture;   // the server's name for the step: the step “title”
  }

  function html() {
    var h = '<div class="cm-wrap"><div class="cm-main"><span class="cm-back" data-go="#/pins" role="link" tabindex="0">' +
      App.util.ico('<path d="M8.5 3.5L5 7l3.5 3.5"/>') + esc(W.back) + '</span>';
    if (S.state === 'missing') return h + '<div class="cm-line note">' + esc(W.missing) + '</div></div></div>';
    if (S.state === 'bad') return h + '<div class="cm-line note">' + esc(W.unreadable) + '</div></div></div>';
    if (S.state !== 'ok' || !S.ans) return h + '</div></div>';
    h += '<h1 class="cm-h1" style="font-family:var(--font-heading);font-weight:var(--weight-heading)">' + esc(W.heading + titleOf(S.ans)) + '</h1>';
    return h + App.compare.html(S.ans.compare) + '</div></div>';
  }

  var off = null;
  var def = {
    built: true, nav: 'pins',
    topbar: function () {
      return '<div class="crumb"><span>' + esc(W.crumb) + '</span></div><span class="grow"></span>';
    },
    mount: function (el, ctx) {
      S = { id: ctx && ctx.params && ctx.params[0] ? ctx.params[0] : '', ans: null, state: 'loading' };
      off = App.compare.onPicked(function (id) { if (S && id === S.id) read(S); });
      poll(S);
    },
    draw: function (el, ctx) {
      if (!S) return;
      var id = ctx && ctx.params && ctx.params[0] ? ctx.params[0] : '';
      if (id !== S.id) { S.id = id; S.ans = null; S.state = 'loading'; read(S); }   // another round's address
      App.compare.attach(el);
      App.util.setHtml(el, html());
    },
    unmount: function () {
      if (off) off();
      off = null; S = null;
    },
    state: function () { return S; }
  };
  App.screen('compare', def);
})();
