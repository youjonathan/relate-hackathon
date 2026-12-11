// Runs the app's frame and screens in node against a made-up page (no browser), then prints JSON.
//
//   node tests/js/app_harness.cjs '<spec as JSON>' [screen-x.js ...]   (or '-' for the spec, read from standard input)
//
// It loads app.js and screen-graph.js, then every file named after the spec (a path, or a bare name
// that is in src/gatekeeper/app/), runs the first draw and prints one JSON line:
//   { hash, sb, tb, screen, els, renders, intros, values, fetched, errors, hasInterval, pending, posted,
//     postResult, steps }
// `sb`, `tb` and `screen` are the HTML of the side bar, the top bar and the shown screen's container;
// `els` holds the HTML of every element by id (the Graph's panel is els.props); `renders` is what
// Bloom.render was given (null to clear); `fetched` is every path asked for, in order; `errors` is
// what console.error was given; `posted` and `postResult` are App.post's requests and its last answer;
// `steps` is one snapshot after each step ({hash, sb, tb, screen, els} and the counts of renders and
// fetched so far). Run it with TZ=UTC for fixed times of day.
//
// The spec (every key is optional):
//   hash      the page's first hash, e.g. "#/graph"
//   answers   { "/api/copies": {...}, ... }: canned answers by path, over the defaults (the example
//             team's three laptops and helpers, one change); any other path answers 404
//   defaults  false: no canned answers but the ones in `answers`
//   clock     what performance.now() says at the start (ms)
//   verAt     the signed time of the default change; noChange: true leaves it out
//   replay    true: this copy is a played session's viewer; own: its own record count; person: the
//             configured person on /api/copies
//   talkScreen  true: a stand-in Talk screen is registered (App.changeHref goes to Talk only when it is loaded)
//   bloom     { versionNumber: false } leaves Bloom's version count out
//   steps     a list, run in order, each followed by a few turns for the answers to arrive:
//               { hash: "#/x" }          set the hash (fires hashchange)
//               { click: "#/x" }         press an element with data-go="#/x"
//               { canvas: { helper: "h2" } | { card: true } | {} }   press the Graph's drawing
//               { clock: 5000 }          set performance.now()
//               { interval: true }       run the frame's once-a-second draw
//               { fire: 2000 }           run the waiting timeouts that were set for 2000 ms
//               { post: "/api/x", body: {} }   call App.post and keep its answer in `postResult`
//               { eval: "App.screenDef('x').f(1)" }   run a JavaScript expression in the page (it sees App and
//                                        window; a promise is waited for) and keep its JSON value: the step's
//                                        snapshot has `value` (null for undefined) and, when the expression threw,
//                                        `evalError`; the output's `values` lists every value in order
//               { click: { attrs: {...}, value: "...", tag: "BUTTON" } }   a click whose target is a fake element
//               { input: { attrs: {...}, value: "..." } }                  an input event, same target
//               { keydown: { key: "Enter", ctrl, meta, shift, alt, attrs, value } }   a key press (target as above)
//             A click with an object (not the string above) goes to every listener the screen added to its
//             container (the `scr` element), then, as a real click bubbles, to the page's root listeners (so a
//             `data-go` attribute in `attrs` navigates), then to `document` and `window` click listeners. input and
//             keydown go to the container's listeners, then `document`'s, then `window`'s. The target has
//             `getAttribute(name)` (null when not given), `hasAttribute`, `value`, `tagName` (`tag`, else "DIV"),
//             `dataset` (the `data-*` attributes), `matches(sel)` and `closest(sel)`: both test the element itself
//             against simple selectors (a tag, `.class`, `#id`, `[attr]`, `[attr="v"]` (also ^= $= *=), joined
//             together, and comma lists; no spaces or `>`). The event has `type`, `target`, `currentTarget`, `key`,
//             `ctrlKey`, `metaKey`, `shiftKey`, `altKey`, `preventDefault()` and `stopPropagation()`; the step's
//             snapshot has `prevented` (true when a listener called preventDefault).
//
// Answers can be a list. `answers[path]` as a JSON array is used one entry per fetch of that path (GET and POST
// counted apart); the last entry repeats. An entry is the JSON answer (status 200), or one of
//   { "$status": 500, "$body": {...} }   answer with that status (a status of 400 or more is not ok; $body is the body)
//   { "$fail": true }                    the fetch itself fails (the promise rejects)
// A path in `answers` that is a POST gets the same: `{ "$status": 409, "$body": {...} }` makes App.post answer
// { status: 409, body }. Every POST the page made is in `posted` ({ path, body }, body the JSON text sent).
// The page's elements: an element found with querySelector('#id') is a new element each time its
// container's innerHTML is set (as in a browser); `firstChild` and `appendChild` keep an element's children
// across that, as a detached element does. Bloom here is a made-up one: its render draws into the element it is
// given and records `renders` (data, or null) and `intros` (true when it drew that element for the first time).
'use strict';
const fs = require('fs'), vm = require('vm'), path = require('path');

const APP_DIR = path.resolve(__dirname, '..', '..', 'src', 'gatekeeper', 'app');
// the spec is the argument, or '-' for standard input (a large spec would not fit on a command line)
const spec = JSON.parse((process.argv[2] === '-' ? fs.readFileSync(0, 'utf8') : process.argv[2]) || '{}');
const named = process.argv.slice(3);

function resolveFile(name) {
  if (fs.existsSync(name)) return path.resolve(name);
  return path.join(APP_DIR, name);
}

const VER = 'version-laptop-q7x2k9ab';
const served = Date.parse('2026-11-28T12:01:00Z');
function defaults() {
  const a = {
    '/api/changes': { changes: spec.noChange ? [] : [{ id: VER, sentence: 'You paste copies from the keyboard',
      idea: 'Clipboard', signer: 'jonathan', at: spec.verAt || '2026-11-28T12:00:00Z', current: true, replaces: [] }] },
    ['/api/graph?version=' + VER]: { version: VER, items: [], links: [], parts: {},
      paths: [
        { helper: 'h1', name: 'Emma helper', answer: 'stop', lit: true, heard_at: '2026-11-28T12:00:07Z', path: { items: [], links: [] } },
        { helper: 'h2', name: 'Matthew helper', answer: null, lit: false, heard_at: null,
          path: { items: [{ kind: 'Version', id: VER }, { kind: 'Agent', id: 'h2', name: 'Matthew helper' }], links: [] } },
        { helper: 'h3', name: 'Jonathan helper', answer: null, lit: false, heard_at: null, path: { items: [], links: [] } }] },
    '/api/helpers': { helpers: [
      { id: 'h1', name: 'Emma helper', tool: 'codex', person: 'emma', laptop: 'emma-laptop', works: [] },
      { id: 'h2', name: 'Matthew helper', tool: 'claude-code', person: 'matthew', laptop: 'matthew-laptop', works: [] },
      { id: 'h3', name: 'Jonathan helper', tool: 'aider', person: 'jonathan', laptop: 'jonathan-laptop', works: [] }] },
    '/api/copies': { copy: spec.replay ? 'jonathan-laptop-replay' : 'jonathan-desk', replay_of: spec.replay ? 'jonathan-laptop' : null,
      served_at: new Date(served).toISOString(), own_records: spec.own || 0, person: spec.person || null,
      others: ['jonathan-laptop', 'emma-laptop', 'matthew-laptop'].map((c) => ({ copy: c, newest_record_at: '2026-11-28T12:00:48Z',
        last_received_at: new Date(served).toISOString() })) },
  };
  return a;
}
const answers = Object.assign(spec.defaults === false ? {} : defaults(), spec.answers || {});
const asked = {};   // how many times each method and path was fetched (for answers given as lists)
function answerFor(method, p) {
  const a = answers[p];
  if (!Array.isArray(a)) return a;
  const k = method + ' ' + p;
  const i = Math.min(asked[k] || 0, a.length - 1);
  asked[k] = (asked[k] || 0) + 1;
  return a[i];
}

// ---- the made-up page ----
const els = {};
let clock = spec.clock || 0, interval = null;
let postResult = null;
const values = [];
const renders = [], fetched = [], errors = [], timeouts = [], posted = [];
const winL = {}, docL = {};
function makeEl(id) {
  const e = { id, style: {}, listeners: {}, kids: {}, _html: '', drawn: false,
    addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); },
    removeEventListener(t, f) { e.listeners[t] = (e.listeners[t] || []).filter((g) => g !== f); },
    querySelector(sel) {
      if (sel.charAt(0) !== '#') return null;
      const id2 = sel.slice(1);
      if (!e.kids[id2]) { e.kids[id2] = makeEl(id2); els[id2] = e.kids[id2]; }   // a new one once innerHTML was set
      return e.kids[id2];
    },
    closest() { return null },
    get firstChild() { return { html: e._html, kids: e.kids }; },
    appendChild(n) { e._html = n.html; e.kids = n.kids; Object.keys(n.kids).forEach((k) => { els[k] = n.kids[k]; }); return n; } };
  Object.defineProperty(e, 'innerHTML', { get() { return e._html; }, set(v) { e._html = v; e.kids = {}; }, enumerable: true });
  return e;
}
function elFor(id) {
  if (!els[id]) els[id] = makeEl(id);
  return els[id];
}
let hash = spec.hash || '';
const location = { get hash() { return hash; }, set hash(v) { hash = v; (winL.hashchange || []).forEach((f) => f()); },
  replace(v) { this.hash = v; } };   // location.replace: the same hash change
const intros = [];
const bloom = { render(g, d) {   // draws into the element it is given: the first drawing of an element is an intro
  renders.push(d);
  if (d) { intros.push(!g.drawn); g.drawn = true; } else g.drawn = false;
} };
if (!(spec.bloom && spec.bloom.versionNumber === false)) bloom.versionNumber = () => 2;
const context = {   // the global object is the window, so window.App is also App
  Bloom: bloom, matchMedia: () => ({ matches: false }), addEventListener(t, f) { (winL[t] = winL[t] || []).push(f); },
  removeEventListener(t, f) { winL[t] = (winL[t] || []).filter((g) => g !== f); },
  console: { log: console.log, error: (m) => errors.push(String(m)) },
  Promise, Date, Object, JSON, Math, String, Array, isNaN, parseInt, encodeURIComponent, decodeURIComponent, RegExp, Error,
  document: { readyState: 'loading', getElementById: elFor,
    querySelector(q) { const m = /^meta\[name="([^"]+)"\]$/.exec(q); const v = m && (spec.meta || {})[m[1]]; return v == null ? null : { getAttribute: () => v }; }, addEventListener(t, f) { (docL[t] = docL[t] || []).push(f); },
    removeEventListener(t, f) { docL[t] = (docL[t] || []).filter((g) => g !== f); } },
  location, performance: { now: () => clock },
  fetch(p, o) {
    const method = (o && o.method) || 'GET';
    fetched.push(p);
    if (method === 'POST') posted.push({ path: p, body: o.body });
    if (!(p in answers)) return Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
    let a = answerFor(method, p), status = 200;
    if (a && typeof a === 'object' && !Array.isArray(a)) {
      if (a.$fail) return Promise.reject(new Error('network down'));
      if ('$status' in a) { status = a.$status; a = a.$body; }
    }
    const body = JSON.stringify(a);
    return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(JSON.parse(body)), text: () => Promise.resolve(body) });
  },
  setTimeout(f, ms) { timeouts.push({ f, ms, done: false }); return timeouts.length; },
  setInterval(f) { interval = f; return 1; },
};
context.window = context;
vm.createContext(context);
const files = ['app.js', 'screen-graph.js'];
named.forEach((n) => { if (!files.includes(path.basename(n))) files.push(n); });
files.forEach((n) => { const p = resolveFile(n); vm.runInContext(fs.readFileSync(p, 'utf8'), context, { filename: p }); });
if (spec.talkScreen) vm.runInContext("App.screen('talk', { built: false, nav: 'talk', topbar: function () { return ''; } });", context);   // the Talk screen's stand-in, so App.changeHref goes to Talk
(docL.DOMContentLoaded || []).forEach((f) => f());

const settle = () => new Promise((r) => setImmediate(r));
async function turns(n) { for (let i = 0; i < (n || 6); i++) await settle(); }
const htmls = () => { const o = {}; Object.keys(els).forEach((k) => { o[k] = els[k].innerHTML; }); return o; };
const snap = () => ({ hash, sb: els.sb ? els.sb.innerHTML : '', tb: els.tb ? els.tb.innerHTML : '',
  screen: els.scr ? els.scr.innerHTML : '', els: htmls(), renders: renders.length, fetched: fetched.length });
function press(target) { return { type: 'click', target }; }

// ---- a fake element for the synthesized events ----
function simpleMatch(el, part) {   // one simple selector: a tag, #id, .class and [attr] pieces joined together
  const text = part.trim();
  if (!text || /[\s>+~]/.test(text.replace(/\[[^\]]*\]/g, ''))) return false;
  const re = /^([A-Za-z][\w-]*)|#([\w-]+)|\.([\w-]+)|\[([\w:-]+)(?:([~^$*]?=)"?([^\]"]*)"?)?\]/y;
  let i = 0, m;
  const classes = String(el.attrs.class || '').split(/\s+/).filter(Boolean);
  while (i < text.length) {
    re.lastIndex = i;
    m = re.exec(text);
    if (!m) return false;
    i = re.lastIndex;
    if (m[1] !== undefined) { if (el.tagName.toLowerCase() !== m[1].toLowerCase()) return false; }
    else if (m[2] !== undefined) { if (el.attrs.id !== m[2]) return false; }
    else if (m[3] !== undefined) { if (classes.indexOf(m[3]) < 0) return false; }
    else {
      const have = el.attrs[m[4]];
      if (have === undefined) return false;
      const want = m[6];
      if (m[5] === '=' && String(have) !== want) return false;
      if (m[5] === '^=' && String(have).indexOf(want) !== 0) return false;
      if (m[5] === '$=' && String(have).slice(-want.length) !== want) return false;
      if (m[5] === '*=' && String(have).indexOf(want) < 0) return false;
      if (m[5] === '~=' && String(have).split(/\s+/).indexOf(want) < 0) return false;
    }
  }
  return true;
}
function fakeTarget(o) {
  const attrs = Object.assign({}, o.attrs || {});
  const t = { attrs, value: o.value === undefined ? '' : o.value, tagName: String(o.tag || 'DIV').toUpperCase(),
    getAttribute: (n) => (n in attrs ? String(attrs[n]) : null), hasAttribute: (n) => n in attrs,
    dataset: {}, matches: (sel) => String(sel).split(',').some((p) => simpleMatch(t, p)),
    closest: (sel) => (t.matches(sel) ? t : null) };
  Object.keys(attrs).forEach((k) => {
    if (k.indexOf('data-') === 0) t.dataset[k.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = String(attrs[k]);
  });
  return t;
}
// Send one event to the shown screen's container, then up the page (root for a click, document, window).
function dispatch(type, o) {
  const ev = { type, target: fakeTarget(o), key: o.key, ctrlKey: !!o.ctrl, metaKey: !!o.meta, shiftKey: !!o.shift,
    altKey: !!o.alt, defaultPrevented: false, currentTarget: null, stopped: false,
    preventDefault() { ev.defaultPrevented = true; }, stopPropagation() { ev.stopped = true; } };
  const chain = [(elFor('scr').listeners[type] || [])];
  if (type === 'click') chain.push(elFor('root').listeners.click || []);
  chain.push(docL[type] || [], winL[type] || []);
  for (const list of chain) {
    list.slice().forEach((f) => { ev.currentTarget = ev.target; f(ev); });
    if (ev.stopped) break;
  }
  return ev.defaultPrevented;
}

let evalValue, evalError, prevented;
async function step(s) {
  evalValue = undefined; evalError = undefined; prevented = undefined;
  if ('hash' in s) location.hash = s.hash;
  if ('clock' in s) clock = s.clock;
  if (s.interval) interval();
  if ('fire' in s) {
    const due = timeouts.filter((t) => !t.done && t.ms === s.fire);
    due.forEach((t) => { t.done = true; t.f(); });
  }
  if (s.click && typeof s.click === 'object') prevented = dispatch('click', s.click);
  else if ('click' in s) {
    const target = { closest: (sel) => (sel.indexOf('[data-go]') >= 0 ? { getAttribute: () => s.click } : null) };
    (elFor('root').listeners.click || []).forEach((f) => f(press(target)));
  }
  if ('canvas' in s) {
    const c = s.canvas || {};
    const target = { closest: (sel) => {
      if (sel.indexOf('[data-helper]') >= 0 && c.helper) return { getAttribute: () => c.helper };
      if (sel.indexOf('.gcard') >= 0 && c.card) return {};
      return null;
    } };
    (elFor('canvas').listeners.click || []).forEach((f) => f(press(target)));
  }
  if ('input' in s) prevented = dispatch('input', s.input || {});
  if ('keydown' in s) prevented = dispatch('keydown', s.keydown || {});
  if ('post' in s) {
    try { postResult = await context.window.App.post(s.post, s.body || {}); } catch (e) { postResult = { error: String(e) }; }
  }
  if ('eval' in s) {
    try {
      const v = await vm.runInContext(s.eval, context, { filename: 'eval' });
      evalValue = v === undefined ? null : JSON.parse(JSON.stringify(v));
      values.push(evalValue);
    } catch (e) { evalError = String(e); values.push(null); }
  }
  await turns();
}

(async () => {
  await turns();
  const steps = [];
  for (const s of spec.steps || []) {
    await step(s);
    const sn = snap();
    if ('eval' in s) { sn.value = evalValue === undefined ? null : evalValue; if (evalError) sn.evalError = evalError; }
    if (prevented !== undefined) sn.prevented = prevented;
    steps.push(sn);
  }
  const out = Object.assign(snap(), { renders, intros, values, fetched, errors, hasInterval: !!interval,
    pending: timeouts.filter((t) => !t.done).map((t) => t.ms), posted: posted.slice(), postResult, steps });
  console.log(JSON.stringify(out));
})();
