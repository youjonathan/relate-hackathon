// Runs the app's frame and screens in node against a made-up page (no browser), then prints JSON.
//
//   node tests/js/app_harness.cjs '<spec as JSON>' [screen-x.js ...]
//
// It loads app.js and screen-graph.js, then every file named after the spec (a path, or a bare name
// that is in src/gatekeeper/app/), runs the first draw and prints one JSON line:
//   { hash, sb, tb, screen, els, renders, fetched, errors, hasInterval, pending, steps }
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
//   bloom     { versionNumber: false } leaves Bloom's version count out
//   steps     a list, run in order, each followed by a few turns for the answers to arrive:
//               { hash: "#/x" }          set the hash (fires hashchange)
//               { click: "#/x" }         press an element with data-go="#/x"
//               { canvas: { helper: "h2" } | { card: true } | {} }   press the Graph's drawing
//               { clock: 5000 }          set performance.now()
//               { interval: true }       run the frame's once-a-second draw
//               { fire: 2000 }           run the waiting timeouts that were set for 2000 ms
//               { post: "/api/x", body: {} }   call App.post and keep its answer in `posted`
'use strict';
const fs = require('fs'), vm = require('vm'), path = require('path');

const APP_DIR = path.resolve(__dirname, '..', '..', 'src', 'gatekeeper', 'app');
const spec = JSON.parse(process.argv[2] || '{}');
const named = process.argv.slice(3);

function resolveFile(name) {
  if (fs.existsSync(name)) return path.resolve(name);
  return path.join(APP_DIR, name);
}

const VER = 'version-laptop-q7x2k9ab';
const served = Date.parse('2026-11-28T12:01:00Z');
function defaults() {
  const a = {
    '/api/changes': { changes: spec.noChange ? [] : [{ id: VER, sentence: 'Volunteers sign up by text',
      idea: 'Shift Match', signer: 'maya', at: spec.verAt || '2026-11-28T12:00:00Z', current: true, replaces: [] }] },
    ['/api/graph?version=' + VER]: { version: VER, items: [], links: [], parts: {},
      paths: [
        { helper: 'h1', name: 'Priya helper', answer: 'stop', lit: true, heard_at: '2026-11-28T12:00:07Z', path: { items: [], links: [] } },
        { helper: 'h2', name: 'Theo helper', answer: null, lit: false, heard_at: null,
          path: { items: [{ kind: 'Version', id: VER }, { kind: 'Agent', id: 'h2', name: 'Theo helper' }], links: [] } },
        { helper: 'h3', name: 'Maya helper', answer: null, lit: false, heard_at: null, path: { items: [], links: [] } }] },
    '/api/helpers': { helpers: [
      { id: 'h1', name: 'Priya helper', tool: 'codex', person: 'priya', laptop: 'priya-laptop', works: [] },
      { id: 'h2', name: 'Theo helper', tool: 'claude-code', person: 'theo', laptop: 'theo-laptop', works: [] },
      { id: 'h3', name: 'Maya helper', tool: 'opencode', person: 'maya', laptop: 'maya-laptop', works: [] }] },
    '/api/copies': { copy: spec.replay ? 'maya-laptop-replay' : 'maya-desk', replay_of: spec.replay ? 'maya-laptop' : null,
      served_at: new Date(served).toISOString(), own_records: spec.own || 0, person: spec.person || null,
      others: ['maya-laptop', 'priya-laptop', 'theo-laptop'].map((c) => ({ copy: c, newest_record_at: '2026-11-28T12:00:48Z',
        last_received_at: new Date(served).toISOString() })) },
  };
  return a;
}
const answers = Object.assign(spec.defaults === false ? {} : defaults(), spec.answers || {});

// ---- the made-up page ----
const els = {};
let clock = spec.clock || 0, interval = null;
let postResult = null;
const renders = [], fetched = [], errors = [], timeouts = [], posted = [];
const winL = {}, docL = {};
function elFor(id) {
  if (els[id]) return els[id];
  const e = { id, innerHTML: '', style: {}, listeners: {},
    addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); },
    querySelector(sel) { return sel.charAt(0) === '#' ? elFor(sel.slice(1)) : null; },
    closest() { return null } };
  els[id] = e;
  return e;
}
let hash = spec.hash || '';
const location = { get hash() { return hash; }, set hash(v) { hash = v; (winL.hashchange || []).forEach((f) => f()); } };
const bloom = { render(g, d) { renders.push(d); } };
if (!(spec.bloom && spec.bloom.versionNumber === false)) bloom.versionNumber = () => 2;
const context = {   // the global object is the window, so window.App is also App
  Bloom: bloom, matchMedia: () => ({ matches: false }), addEventListener(t, f) { (winL[t] = winL[t] || []).push(f); },
  console: { log: console.log, error: (m) => errors.push(String(m)) },
  Promise, Date, Object, JSON, Math, String, Array, isNaN, parseInt, encodeURIComponent, decodeURIComponent, RegExp, Error,
  document: { readyState: 'loading', getElementById: elFor, addEventListener(t, f) { (docL[t] = docL[t] || []).push(f); } },
  location, performance: { now: () => clock },
  fetch(p, o) {
    const method = (o && o.method) || 'GET';
    fetched.push(p);
    if (method === 'POST') posted.push({ path: p, body: o.body });
    if (!(p in answers)) return Promise.resolve({ ok: false, status: 404, text: () => Promise.resolve('') });
    const body = JSON.stringify(answers[p]);
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(JSON.parse(body)), text: () => Promise.resolve(body) });
  },
  setTimeout(f, ms) { timeouts.push({ f, ms, done: false }); return timeouts.length; },
  setInterval(f) { interval = f; return 1; },
};
context.window = context;
vm.createContext(context);
const files = ['app.js', 'screen-graph.js'];
named.forEach((n) => { if (!files.includes(path.basename(n))) files.push(n); });
files.forEach((n) => { const p = resolveFile(n); vm.runInContext(fs.readFileSync(p, 'utf8'), context, { filename: p }); });
(docL.DOMContentLoaded || []).forEach((f) => f());

const settle = () => new Promise((r) => setImmediate(r));
async function turns(n) { for (let i = 0; i < (n || 6); i++) await settle(); }
const htmls = () => { const o = {}; Object.keys(els).forEach((k) => { o[k] = els[k].innerHTML; }); return o; };
const snap = () => ({ hash, sb: els.sb ? els.sb.innerHTML : '', tb: els.tb ? els.tb.innerHTML : '',
  screen: els.scr ? els.scr.innerHTML : '', els: htmls(), renders: renders.length, fetched: fetched.length });
function press(target) { return { type: 'click', target }; }

async function step(s) {
  if ('hash' in s) location.hash = s.hash;
  if ('clock' in s) clock = s.clock;
  if (s.interval) interval();
  if ('fire' in s) {
    const due = timeouts.filter((t) => !t.done && t.ms === s.fire);
    due.forEach((t) => { t.done = true; t.f(); });
  }
  if ('click' in s) {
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
  if ('post' in s) postResult = await context.window.App.post(s.post, s.body || {});
  await turns();
}

(async () => {
  await turns();
  const steps = [];
  for (const s of spec.steps || []) { await step(s); steps.push(snap()); }
  const out = Object.assign(snap(), { renders, fetched, errors, hasInterval: !!interval,
    pending: timeouts.filter((t) => !t.done).map((t) => t.ms), posted: posted.slice(), postResult, steps });
  console.log(JSON.stringify(out));
})();
