// The Settings screen (#/settings, and #/rights while the switch tabs_seven is on): one plain page with sections.
// Claude (which one answers, and how to connect) is the first, above every other section. Rights is the next (the Rights screen's own reading, switches and signing, from screen-rights.js's App.rightsSection;
// shown while the switch team_calls is on), "Sky behind the app" the second (its switch is drawn by sky.js and pressed
// by sky.js's own listener). A route that carries the section 'rights' scrolls Rights into view once, on arrival.
// A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;

  // stand-in words (picks page)
  var W = { heading: 'Settings', sky: 'Sky behind the app' };
  // stand-in words (picks page)
  var C = {
    heading: 'Claude', checking: 'Checking\u2026', key: 'Answering now: your Anthropic key.', claude: 'Answering now: your Claude Code.', none: 'None connected.',
    runs: 'A key runs Talk, drafting a change and the Event fill-in. Research, Design versions and the overnight run need Claude Code.',
    how: 'To use a key, quit All-Nighter, open Terminal, paste this line, paste your key when it asks (it shows nothing), then start the app from that same window with: "/Applications/All-Nighter.app/Contents/MacOS/All-Nighter". Opening it from the Dock does not pass the key on.',
    copy: 'Copy the line'
  };
  var KEY_LINE = 'read -rs "ANTHROPIC_API_KEY?Paste your Anthropic key, then press Return: "; export ANTHROPIC_API_KEY';

  var S = null;   // the shown screen's state; null when it is not shown

  function rightsOn() { return App.switchOn('team_calls') && !!App.rightsSection; }

  function claudeHtml() {
    var src = S && S.source;
    var line = src === null || src === undefined ? C.checking : (src === 'key' ? C.key : (src === 'claude' ? C.claude : C.none));
    return '<section class="st-sec st-claude" id="st-claude" aria-label="' + esc(C.heading) + '"><h2 class="st-h2">' + esc(C.heading) + '</h2>' +
      '<p class="st-now">' + esc(line) + '</p><p class="st-p">' + esc(C.runs) + '</p><p class="st-p">' + esc(C.how) + '</p>' +
      '<div class="st-line"><code class="st-code">' + esc(KEY_LINE) + '</code>' + (U.copyButtonHtml ? U.copyButtonHtml(KEY_LINE, C.copy) : '') + '</div></section>';
  }

  function html() {
    var h = '<div class="st-wrap"><div class="st-main"><h1 class="st-h1">' + esc(W.heading) + '</h1>';
    h += claudeHtml();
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
      var mounted = S = { rights: false, scrolled: false, source: null };
      App.get('/api/assistant').then(function (a) { return a && a.source; }, function () { return 'none'; }).then(function (src) {
        if (S !== mounted) return;
        mounted.source = src === 'key' || src === 'claude' ? src : 'none';   // the relay does not answer Talk, so it counts as none
        App.redraw();
      });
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
