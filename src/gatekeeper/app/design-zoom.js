// The Design screen's large view (#/design, switches `pins` and `pins_options`): App.designZoom.html(spec, n, opts) draws one
// version of a design round large, centred over the screen's own area on a dimmed backdrop, in the same drawn iPhone as the
// product (the markup holds a `.dz-zoom-phone[data-dz-phone]` holder; screen-design.js draws the kit's phone into it and moves
// the screen's content into the phone's screen). An item with a safe `try` address shows as a live page in a sandboxed frame
// (the same sandbox as product-live.js, so taps, typing and scrolling work); any other item shows its picture, and an item
// with no picture says so. The view shows the version's number and title, the helper's pick mark, "Picked" or "Kept", "Use
// this" (the very same button the stage draws, so App.compare.attach posts it), Previous and Next with "2 of 4", and "Back to
// all versions". The buttons carry data-dz="zoom-prev", "zoom-next" and "zoom-close"; screen-design.js handles them.
// The view root carries tabindex="-1", so a click on its picture or text leaves focus inside it and the keys reach screen-design.js.
// trapTab keeps Tab inside the view. Every text from the server is set through esc, never as markup.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var esc = App.util.esc;
  var SANDBOX = 'allow-scripts allow-forms allow-same-origin';   // product-live.js's sandbox, not loosened

  // stand-in words (picks page)
  var W = {
    version: 'Version ',
    use: 'Use this',
    prev: 'Previous',
    next: 'Next',
    prevLabel: 'Previous version',
    nextLabel: 'Next version',
    close: 'Back to all versions',
    of: ' of ',
    advised: '’s pick',
    fallbackWho: 'All-Nighter',
    picked: 'Picked',
    kept: 'Kept',
    none: 'No picture was taken.',
    liveTitle: 'The version, live'
  };

  function list(x) { return Array.isArray(x) ? x : []; }
  function safeUrl(u) { return /^(\/|https?:)/.test(String(u || '')) ? String(u) : ''; }

  function indexOf(spec, n) {   // the position of version n among the items, or -1
    var items = list(spec && spec.items);
    for (var i = 0; i < items.length; i++) if (Number(items[i].n) === Number(n)) return i;
    return -1;
  }

  // The compare view keeps whether a pick is on its way and the plain reason a pick was refused, by round id; they show in the
  // stage's own markup, so they are read from there.
  function pickState(spec, n) {
    var h = App.compare.html(spec, { stage: true }) || '';
    var busy = new RegExp('data-cv-pick="' + Number(n) + '"[^>]*disabled').test(h);
    var m = /<div class="cv-err[^"]*" role="status">([\s\S]*?)<\/div>/.exec(h);
    return { busy: busy, err: m ? m[1] : '' };   // err is already escaped
  }

  function screenHtml(it) {
    var live = safeUrl(it.try), src = safeUrl(it.url);
    if (live) return '<iframe class="dz-zoom-live" sandbox="' + SANDBOX + '" referrerpolicy="no-referrer" title="' + esc(W.liveTitle) + '" src="' + esc(live) + '"></iframe>';
    if (src) return '<img class="dz-zoom-img" alt="" draggable="false" src="' + esc(src) + '">';
    return '<div class="dz-zoom-nopic">' + esc(W.none) + '</div>';
  }

  function html(spec, n, opts) {
    var i = indexOf(spec, n);
    if (i < 0) return '';
    var items = list(spec.items), it = items[i], count = items.length;
    var who = (opts && opts.who) || (spec.advice && spec.advice.who) || W.fallbackWho;
    var advised = spec.advice && spec.advice.n != null && Number(spec.advice.n) === Number(it.n);
    var st = pickState(spec, it.n);
    var h = '<div class="dz-zoom" tabindex="-1" role="dialog" aria-modal="true" aria-label="' + esc(W.version + it.n + ': ' + it.title) + '" data-dz-zoom-n="' + esc(it.n) + '">';
    h += '<div class="dz-zoom-back" data-dz="zoom-close"></div><div class="dz-zoom-box">';
    h += '<div class="dz-zoom-top"><button type="button" class="btn sm dz-zoom-close" data-dz="zoom-close">' + esc(W.close) + '</button></div>';
    h += '<div class="dz-zoom-row"><div class="dz-zoom-phone" data-dz-phone><div class="dz-zoom-screen">' + screenHtml(it) + '</div></div>';
    h += '<div class="dz-zoom-side"><div class="dz-zoom-num s12 t3">' + esc(W.version + it.n) + '</div><div class="dz-zoom-title">' + esc(it.title) + '</div>';
    if (advised) h += '<div class="dz-zoom-mark s12">' + esc(who + W.advised) + '</div>';
    if (it.state === 'picked') h += '<div class="dz-zoom-state dz-zoom-picked s12">' + esc(W.picked) + '</div>';
    else if (it.state === 'kept' && spec.pick) h += '<div class="dz-zoom-state s12 t3">' + esc(W.kept) + '</div>';
    if (spec.can_pick && !spec.pick) {
      h += '<div class="dz-zoom-use" data-cv="' + esc(spec.id) + '"><button type="button" class="btn sm pri cv-pick" data-cv-pick="' + esc(it.n) + '" data-cv-id="' + esc(spec.id) + '" data-cv-url="' + esc(spec.pick_url) + '"' + (st.busy ? ' disabled' : '') + '>' + esc(W.use) + '</button></div>';
    }
    if (st.err) h += '<div class="dz-zoom-err s12 red" role="status">' + st.err + '</div>';
    h += '<div class="dz-zoom-step"><button type="button" class="btn sm" data-dz="zoom-prev" aria-label="' + esc(W.prevLabel) + '"' + (count < 2 ? ' disabled' : '') + '>' + esc(W.prev) + '</button>' +
      '<button type="button" class="btn sm" data-dz="zoom-next" aria-label="' + esc(W.nextLabel) + '"' + (count < 2 ? ' disabled' : '') + '>' + esc(W.next) + '</button></div>';
    h += '<div class="dz-zoom-pos s12 t3">' + esc((i + 1) + W.of + count) + '</div>';
    return h + '</div></div></div></div>';
  }

  // Tab and Shift+Tab stay inside the view: `root` is the view, `active` the focused element. Returns true when it moved focus.
  function trapTab(e, root, active) {
    if (!e || e.key !== 'Tab' || !root || !root.querySelectorAll) return false;
    var all = root.querySelectorAll('button:not([disabled]),iframe,[tabindex]:not([tabindex="-1"])');
    if (!all.length) { if (e.preventDefault) e.preventDefault(); return true; }
    var first = all[0], last = all[all.length - 1];
    var inside = active && (active === root || (root.contains && root.contains(active)));
    var go = null;
    if (!inside || active === root) go = e.shiftKey ? last : first;   // the view itself holds focus after a click on its picture or text
    else if (e.shiftKey && active === first) go = last;
    else if (!e.shiftKey && active === last) go = first;
    if (!go) return false;
    if (e.preventDefault) e.preventDefault();
    if (go.focus) go.focus();
    return true;
  }

  App.designZoom = { html: html, trapTab: trapTab, indexOf: indexOf, safeUrl: safeUrl, SANDBOX: SANDBOX };
})();
