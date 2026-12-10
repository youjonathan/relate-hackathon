// "From Talk" on a change's page (docs/talk.md): with the switch `talk` on, a change that a person confirmed from what Talk
// drafted shows one line, "From Talk: Jonathan asked at 11:02: “…”", linking to that turn in Talk. App.talkRecord(versionId)
// returns the line's html ('' with the switch off or when no turn led to the change). It reads GET /api/talk (each turn's
// `became`: the ids of the changes it led to) every 10 s while its screen is shown, and starts that read itself, only with
// the switch on. Every text from the server is set as text, never as markup. A classic script that registers with window.App.
(function () {
  'use strict';

  var U = App.util;
  var esc = U.esc;
  var EVERY_MS = 10000;
  var ASKED_MAX = 200;

  var turns = [];     // the last good answer's turns
  var w = null;       // the watch; one on the screen shown, started again when its screen was left

  function oneLine(text) { return String(text == null ? '' : text).replace(/\s+/g, ' ').trim(); }
  function cut(text) { return text.length > ASKED_MAX ? text.slice(0, ASKED_MAX - 1).replace(/\s+$/, '') + '…' : text; }

  function turnFor(id) {
    for (var i = 0; i < turns.length; i++) {
      var t = turns[i];
      if (t && t.kind !== 'says' && t.by && Array.isArray(t.became) && t.became.indexOf(id) >= 0) return t;
    }
    return null;
  }

  App.talkRecord = function (id) {
    if (!App.switchOn('talk') || !id) return '';
    if (!w || w.stopped) w = App.watch('/api/talk', EVERY_MS, function (json) { turns = json && Array.isArray(json.turns) ? json.turns : []; });
    var t = turnFor(id);
    if (!t) return '';
    var at = U.clockTime(t.at);
    return '<div class="tr-from t3">From <span class="tr-go" role="link" tabindex="0" data-go="#/talk/' + esc(encodeURIComponent(t.id)) + '">Talk</span>: ' +
      esc(U.personName(t.by)) + ' asked' + (at ? ' at ' + esc(at) : '') + ': “' + esc(cut(oneLine(t.asked))) + '”</div>';
  };
})();
