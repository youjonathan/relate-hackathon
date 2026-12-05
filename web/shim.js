// The page's stand-in for the page server (docs/web-page.md). A classic script, loaded before app.js.
// It replaces window.fetch for addresses that start with /api/ and answers them from the replayed
// database; every other address goes to the real fetch untouched. Responses are real Response
// objects with JSON bodies, so the app's get/post work unchanged.
//
// The contract of web/answers/*.js (labels.js, sorting.js, pagedata.js, event.js): each is a classic
// script that adds functions to window.RelateAnswers (creating it if absent). Each function takes
// the context `ctx` from replay.context(queries) (its `now` is the page's clock) plus the route's
// argument, returns the JSON object the page server returns for that route, and throws an error
// with a numeric `status` (404 for an unknown id) when the page server would answer with that
// status. The functions are copies(ctx), changes(ctx), change(ctx, id), helpers(ctx),
// graph(ctx, versionId) and event(ctx, idea).
//
// page.js calls RelateShim.ready(fn) with a function that gives a fresh context, or
// RelateShim.fail(reason) when the replay could not load. Calls made before either wait.
(function () {
  'use strict';

  var NO_WRITE = 'This page shows a saved session; signing and writing need the app on your laptop (./try).';
  var NO_PERSON = 'this page server was started without --person, so it signs for nobody';   // appwrites._need_person
  var realFetch = window.fetch.bind(window);

  var contextFn = null;   // gives a fresh context once the replay is ready
  var failure = null;     // the reason the replay could not load
  var waiting = [];

  function settle() {
    var list = waiting;
    waiting = [];
    list.forEach(function (f) { f(); });
  }
  function ready() {
    if (contextFn || failure) return Promise.resolve();
    return new Promise(function (resolve) { waiting.push(resolve); });
  }

  function reply(status, body) {
    return new Response(JSON.stringify(body), { status: status, headers: { 'Content-Type': 'application/json' } });
  }
  function refuse(status, reason) { return reply(status, { ok: false, reason: reason }); }

  // route name -> [function name, how to call it from the parsed address]
  function route(pathname, params) {
    var m;
    if (pathname === '/api/copies') return ['copies', function (ctx, f) { return f(ctx); }];
    if (pathname === '/api/changes') return ['changes', function (ctx, f) { return f(ctx); }];
    if (pathname === '/api/helpers') return ['helpers', function (ctx, f) { return f(ctx); }];
    if (pathname === '/api/graph') return ['graph', function (ctx, f) { return f(ctx, params.get('version')); }];
    if (pathname === '/api/event') return ['event', function (ctx, f) { return f(ctx, params.get('idea')); }];
    m = /^\/api\/changes\/([^\/]+)$/.exec(pathname);
    if (m) {
      var id;
      try { id = decodeURIComponent(m[1]); } catch (e) { id = m[1]; }
      return ['change', function (ctx, f) { return f(ctx, id); }];
    }
    return null;
  }

  function answer(raw, method) {
    var u = new URL(raw, 'http://page.invalid');
    var pathname = u.pathname;
    if (pathname === '/api/passkey' && (method === 'GET' || method === 'HEAD')) return Promise.resolve(refuse(503, NO_PERSON));
    var r = method === 'GET' || method === 'HEAD' ? route(pathname, u.searchParams) : null;
    if (!r) return Promise.resolve(refuse(501, NO_WRITE));
    return ready().then(function () {
      if (failure) return refuse(503, failure);
      var fns = window.RelateAnswers;
      var f = fns && fns[r[0]];
      if (typeof f !== 'function') return refuse(503, 'This page’s answer for ' + pathname + ' is not loaded.');
      try {
        return reply(200, r[1](contextFn(), f.bind(fns)));
      } catch (e) {
        var status = e && typeof e.status === 'number' ? e.status : (e && e.name === 'NotFound' ? 404 : 500);
        return refuse(status, e && e.message ? e.message : 'The page could not work out this answer.');
      }
    });
  }

  window.fetch = function (input, init) {
    var raw = typeof input === 'string' ? input : (input && input.url) || String(input);
    if (raw.indexOf('/api/') !== 0) return realFetch(input, init);
    var method = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    return answer(raw, method);
  };

  window.RelateShim = {
    ready: function (fn) { contextFn = fn; settle(); },
    fail: function (reason) { failure = String(reason); settle(); }
  };
})();
