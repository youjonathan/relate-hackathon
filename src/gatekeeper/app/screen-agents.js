// The Agents screen (docs/agents-screen.md): start, watch, review and merge AI coding helpers on parts of the
// plan, and "Pull an all-nighter". A classic script that registers with window.App. This is the seam's stub:
// registered as not built, reachable at #/agents only (no side bar row).
(function () {
  'use strict';
  App.screen('agents', {
    built: false, nav: '',
    topbar: function () { return '<div class="crumb"><span>Agents</span></div><span class="grow"></span>'; }
  });
})();
