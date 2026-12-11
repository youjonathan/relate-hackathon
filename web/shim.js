// The page's stand-in for the page server (docs/web-page.md). A classic script, loaded before app.js.
// It replaces window.fetch for addresses that start with /api/ and answers them from the replayed
// database; every other address goes to the real fetch untouched. Responses are real Response
// objects with JSON bodies, so the app's get/post work unchanged.
//
// The contract of web/answers/*.js (labels.js, sorting.js, pagedata.js, event.js, notes.js): each is a classic
// script that adds functions to window.RelateAnswers (creating it if absent). Each function takes
// the context `ctx` from replay.context(queries) (its `now` is the page's clock) plus the route's
// argument, returns the JSON object the page server returns for that route, and throws an error
// with a numeric `status` (404 for an unknown id) when the page server would answer with that
// status. The functions are copies(ctx), changes(ctx), change(ctx, id), helpers(ctx),
// graph(ctx, versionId), event(ctx, idea) and notes(ctx) (answers/notes.js).
//
// RelateShim.route(fn) lets a mode of the page answer /api/ calls itself (web/try.js, docs/web-page.md "Try it
// yourself"). With none set, every answer is as above. With one set, each /api/ request first calls
// fn({ path, method, params, body }): path as normalised here, params its URLSearchParams, body the JSON
// body of a POST with a string body (else null). A return of null or undefined goes on to the routing
// above; a return of { status, body } is answered as a JSON response with that status; a Promise of
// either is awaited. A route function that throws (or whose Promise fails) is answered with status 500 and
// { ok: false, reason }, and logged to the console; fetch itself never throws on it, so the app's polling goes on.
// RelateShim.clean(fn) sets a function that every body the shim works out itself passes through before it is
// answered (try.js leaves held lines out of the screens' answers with it).
//
// page.js calls RelateShim.ready(fn) with a function that gives a fresh context, or
// RelateShim.fail(reason) when the replay could not load. Calls made before either wait.
(function () {
  'use strict';

  var NO_WRITE = 'This page shows a saved session; confirming and writing need the app on your laptop (./try).';
  var NO_PERSON = 'this page server was started without --person, so it confirms for nobody';   // appwrites._need_person
  var realFetch = window.fetch.bind(window);

  var contextFn = null;   // gives a fresh context once the replay is ready
  var failure = null;     // the reason the replay could not load
  var waiting = [];
  var cleanFn = null;     // try.js: every body the shim works out passes through it
  var routeFn = null;     // try.js: answers a request first, or returns null to let the routing above go on
  var tryMode = typeof location !== 'undefined' && /[?&]try(=|&|$)/.test(location.search);   // the address asks for Try it yourself; no address (Node) is not Try mode
  var holding = [];       // requests that came before try.js set its route (the first reads of the app)
  var hook = null;        // page.js: called with a route name and 'before' just ahead of each answer

  function settle() {
    var list = waiting;
    waiting = [];
    list.forEach(function (f) { f(); });
  }
  function release() {
    var list = holding;
    holding = [];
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

  // The page server reads an address as urlsplit(path).path.rstrip("/") and takes the first value of a
  // query name, ignoring blank ones (parse_qs); a name with no value is the same as no name.
  function firstValue(params, name) {
    var list = params.getAll(name).filter(function (v) { return v !== ''; });
    return list.length ? list[0] : null;
  }

  // route name -> [function name, how to call it from the parsed address]
  function route(path, params) {
    if (path === '/api/copies') return ['copies', function (ctx, f) { return f(ctx); }];
    if (path === '/api/changes') return ['changes', function (ctx, f) { return f(ctx); }];
    if (path === '/api/helpers') return ['helpers', function (ctx, f) { return f(ctx); }];
    if (path === '/api/graph') return ['graph', function (ctx, f) { return f(ctx, firstValue(params, 'version')); }];
    if (path === '/api/notes') return ['notes', function (ctx, f) { return f(ctx); }];
    if (path === '/api/event') return ['event', function (ctx, f) { return f(ctx, firstValue(params, 'idea')); }];
    if (path.indexOf('/api/changes/') === 0) {   // the rest of the address is the id, as the page server reads it
      var id = path.slice('/api/changes/'.length);
      return ['change', function (ctx, f) { return f(ctx, id); }];
    }
    return null;
  }

  // What the page waits for after a jump of the clock: the answers the app asks for, given for the new
  // clock. page.js calls RelateShim.expect(names, done); done runs once every name has been answered
  // for the new clock (the graph only after the changes answer that comes before it in the app's poll).
  var want = null;
  function noted(name, body) {
    if (!want) return;
    if (name === 'graph' && !want.got.changes) return;   // an answer asked before the jump's changes answer
    want.got[name] = true;
    if (name === 'changes' && body && body.changes && !body.changes.length) delete want.need.graph;   // no version, no graph to ask for
    var left = Object.keys(want.need).filter(function (n) { return !want.got[n]; });
    if (!left.length) {
      var done = want.done;
      want = null;
      done();
    }
  }

  function answer(raw, method, init) {
    if (tryMode && !routeFn && !failure) {   // try.js has not set its route yet: the request waits for it (or for a failure)
      return new Promise(function (resolve) { holding.push(resolve); }).then(function () { return answer(raw, method, init); });
    }
    var u = new URL(raw, 'http://page.invalid');
    var path = u.pathname.replace(/\/+$/, '') || '/';
    if (routeFn) {
      var body = null;
      if (method === 'POST' && init && typeof init.body === 'string') {
        try { body = JSON.parse(init.body); } catch (e) { body = null; }
      }
      var asked;
      try { asked = Promise.resolve(routeFn({ path: path, method: method, params: u.searchParams, body: body })); }
      catch (e) { asked = Promise.reject(e); }
      return asked.then(function (r) {
        return r ? reply(r.status, r.body) : plain(raw, method, u, path, init);
      }).catch(function (e) {
        console.error('The page could not answer ' + method + ' ' + path + ': ' + (e && e.message ? e.message : e));
        return refuse(500, 'The page could not work out this answer.');
      });
    }
    return plain(raw, method, u, path, init);
  }

  function plain(raw, method, u, path, init) {
    // the Notes page's seen mark (`POST /api/notes/seen`): a visitor has no laptop to keep it on, so it answers 200 and saves nothing
    if (path === '/api/notes/seen' && method === 'POST') {
      var sent = {};
      try { sent = JSON.parse(init && typeof init.body === 'string' ? init.body : '{}') || {}; } catch (e) { sent = {}; }
      var mark = function (v) { return typeof v === 'string' && v.length <= 200 ? v : ''; };
      return ready().then(function () {
        return failure ? refuse(503, failure) : reply(200, { seen: { edit: mark(sent.edit), version: mark(sent.version), at: contextFn().now } });
      });
    }
    // the page server answers 405 to every method but GET (and the POSTs of its write routes)
    if (method !== 'GET' && method !== 'POST') {
      return Promise.resolve(new Response(JSON.stringify({ ok: false, reason: 'this address answers only GET' }),
        { status: 405, headers: { 'Content-Type': 'application/json', Allow: 'GET' } }));
    }
    if (path === '/api/passkey' && method === 'GET') return Promise.resolve(refuse(503, NO_PERSON));
    // the sky behind the app asks for the demo's finished parts; this page answers {demo: null}: the step states of answers/event.js (demoSteps) are not connected to this answer and carry no parts, so its sky shows no stars for finished demo steps
    if (path === '/api/demo' && method === 'GET') return Promise.resolve(reply(200, { demo: null }));
    var r = method === 'GET' ? route(path, u.searchParams) : null;
    if (!r) return Promise.resolve(refuse(501, NO_WRITE));
    // the answer is for the clock at the moment of the request (once the replay is there)
    function respond() {
      if (failure) return refuse(503, failure);
      var fns = window.RelateAnswers;
      var f = fns && fns[r[0]];
      if (typeof f !== 'function') return refuse(503, 'This page\u2019s answer for ' + path + ' is not loaded.');
      var res;
      try {
        if (hook) hook(r[0], 'before');
        var body = r[1](contextFn(), f.bind(fns));
        if (r[0] === 'copies') body = Object.assign({}, body, { person: null });   // the page server adds the person; a visitor has none
        if (cleanFn) body = cleanFn(body);
        res = reply(200, body);
        noted(r[0], body);
      } catch (e) {
        var status = e && typeof e.status === 'number' ? e.status : (e && e.name === 'NotFound' ? 404 : 500);
        res = refuse(status, e && e.message ? e.message : 'The page could not work out this answer.');
      }
      return res;
    }
    if (contextFn || failure) return Promise.resolve(respond());
    return ready().then(respond);
  }

  window.fetch = function (input, init) {
    var raw = typeof input === 'string' ? input : (input && input.url) || String(input);
    if (raw.indexOf('/api/') !== 0) return realFetch(input, init);
    var method = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    return answer(raw, method, init);
  };

  // The switch demo_tests, read once from the app's own switch file; off if it cannot be read. No other switch is read,
  // and /api/switches stays unanswered. Every context carries it as switches: {demo_tests: <value>} (answers/event.js).
  var demoTests = false;
  // Not in Try mode: there the story's own switches answer decides (try.js), and the file is not read.
  var switchesRead = tryMode ? Promise.resolve() : realFetch('../src/gatekeeper/app/switches.json').then(function (r) { return r.ok ? r.json() : null; })
    .then(function (j) { demoTests = !!(j && j.demo_tests === true); }, function () {});
  function withSwitches(fn) {
    return function () { return Object.assign({}, fn.apply(this, arguments), { switches: { demo_tests: demoTests } }); };
  }

  window.RelateShim = {
    ready: function (fn) {
      // Try mode: the story's own /api/switches answer decides the switches; no switch is read or put on a context here
      if (tryMode) { contextFn = fn; settle(); return; }
      switchesRead.then(function () { contextFn = withSwitches(fn); settle(); });   // answers wait for the one switch file read
    },
    fail: function (reason) { failure = String(reason); settle(); release(); },
    expect: function (need, done) {
      var n = {};
      need.forEach(function (name) { n[name] = true; });
      want = { need: n, got: {}, done: done };
    },
    cancel: function () { want = null; },
    onAnswer: function (fn) { hook = fn; },
    clean: function (fn) { cleanFn = typeof fn === 'function' ? fn : null; },
    route: function (fn) { routeFn = typeof fn === 'function' ? fn : null; release(); }
  };
})();
