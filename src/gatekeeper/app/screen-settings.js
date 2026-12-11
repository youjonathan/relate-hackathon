// The Settings screen (#/settings, and #/rights while the switch tabs_seven is on): one plain page with sections.
// Rights is the first (the Rights screen's own reading, switches and signing, from screen-rights.js's App.rightsSection;
// shown while the switch team_calls is on), "Sky behind the app" the second (its switch is drawn by sky.js and pressed
// by sky.js's own listener). A route that carries the section 'rights' scrolls Rights into view once, on arrival.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  // stand-in words (picks page)
  var W = { heading: 'Settings', sky: 'Sky behind the app' };

  var S = null;   // the shown screen's state; null when it is not shown

  function rightsOn() { return App.switchOn('team_calls') && !!App.rightsSection; }

  function html() {
    var h = '<div class="st-wrap"><div class="st-main"><h1 class="st-h1">' + esc(W.heading) + '</h1>';
    if (rightsOn()) {
      h += '<section class="st-sec" id="st-rights" aria-label="' + esc(App.rightsSection.heading()) + '"><h2 class="st-h2">' + esc(App.rightsSection.heading()) + '</h2>' +
        App.rightsSection.html() + '</section>';
    }
    if (window.Sky && window.Sky.switchHtml) {
      h += '<section class="st-sec st-sky" id="st-sky" aria-label="' + esc(W.sky) + '">' + window.Sky.switchHtml() + '</section>';
    }
    return h + '</div></div>';
  }

  var def = {
    built: true, nav: 'settings',
    topbar: function () { return '<div class="crumb"><span>' + esc(W.heading) + '</span></div><span class="grow"></span>'; },
    mount: function (el, ctx) {
      S = { rights: false, scrolled: false };
      if (rightsOn()) { App.rightsSection.mount(); S.rights = true; }
    },
    draw: function (el, ctx) {
      if (!S) return;
      if (rightsOn() && !S.rights) { App.rightsSection.mount(); S.rights = true; }   // the switches were read after the screen was shown
      U.setHtml(el, html());
      if (S.rights) App.rightsSection.after(el);
      if (!(ctx && ctx.section === 'rights')) S.scrolled = false;   // leaving the Rights address lets the next arrival scroll again
      if (!S.scrolled && ctx && ctx.section === 'rights' && rightsOn()) {
        var n = el.querySelector ? el.querySelector('#st-rights') : null;
        S.scrolled = true;
        if (n && n.scrollIntoView) n.scrollIntoView();
      }
    },
    unmount: function () {
      if (S && S.rights) App.rightsSection.unmount();
      S = null;
    },
    state: function () { return S; }
  };
  App.screen('settings', def);
})();
