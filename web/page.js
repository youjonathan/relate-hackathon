// The judges' no-install page (docs/web-page.md): loads the Relate WebAssembly build and a saved
// session's replay, keeps the page's own clock, and runs the control bar and the query drawer. The
// app's screens read their answers through shim.js from the database this file holds at the clock's
// step. ESM; no outside library.
import { openReplay, loadRelateBrowser } from './replay.js';

const FAST = 40;              // quiet stretches run this many times faster than real time (tools/graph-recording PACE)
const BEFORE_MS = 30 * 1000;  // real time from this long before a signed change of mind ...
const AFTER_MS = 40 * 1000;   // ... to this long after it
const TICK_MS = 100;
const ROW_CAP = 200;
const DOCS_PAGE = '../docs/look-at-the-graph.md';
const DOCS_VERSION = 'version-maya-2';   // the version id the docs' queries are written for
const NEWEST_REPLACING = 'MATCH (v:Version)-[:REPLACES]->(:Version) RETURN v.id AS id ORDER BY v.at DESC, v.id DESC LIMIT 1';
const NEWEST_ANY = 'MATCH (v:Version) RETURN v.id AS id ORDER BY v.at DESC, v.id DESC LIMIT 1';
const LOCAL_RUN = 'To run it from a folder on your laptop: `python3 -m http.server 8000` in the repo\'s top folder, then open http://localhost:8000/web/ (browsers do not load WebAssembly from file://).';

const $ = (id) => document.getElementById(id);

let relate = null;      // the imported relate.js
let replay = null;      // the session's replay.json
let replayer = null;    // openReplay(...): the database and its position
let queries = null;     // web/queries.json
let first = 0, last = 0;       // the session's first and last step times (ms)
let times = [];                // the distinct step times (ms), ascending
let windows = [];              // [start, end] ms around each signed change of mind
let clock = 0;                 // the page's clock (ms)
let playing = false, timer = null, lastWall = 0;
let versionId = DOCS_VERSION;  // the id the drawer's queries use
let docQueries = [];           // [{label, text}] read from the docs page

// ---- small helpers ----
function iso(ms) { return new Date(Math.floor(ms / 1000) * 1000).toISOString().replace('.000Z', 'Z'); }
function whenText(ms) {
  const d = new Date(ms);
  const p = (n) => String(n).padStart(2, '0');
  const zone = (new Intl.DateTimeFormat([], { timeZoneName: 'short' }).formatToParts(d).find((x) => x.type === 'timeZoneName') || {}).value || '';
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}${zone ? ' ' + zone : ''}`;
}
function setStatus(text, bad) {
  const el = $('rp-status');
  el.textContent = text;
  el.classList.toggle('rp-error', !!bad);
}
function fail(text) {
  document.body.dataset.rpState = 'failed';
  setStatus(text, true);
  if (window.RelateShim) window.RelateShim.fail(text);
}
async function getJson(url, what) {
  let r;
  try { r = await fetch(url); } catch (e) { throw new Error(`${what} did not load (${e.message || e}). ${LOCAL_RUN}`); }
  if (!r.ok) throw new Error(`${what} did not load (${r.status} for ${url}). ${LOCAL_RUN}`);
  try { return await r.json(); } catch (e) { throw new Error(`${what} is not valid JSON (${url}).`); }
}

// ---- the clock and the database ----
function stepNumber() { return replayer.stepAtTime(iso(clock)); }
function setClock(ms) {
  clock = Math.min(last, Math.max(first, ms));
  const n = stepNumber();
  if (n !== replayer.position()) {
    try { replayer.seek(n); } catch (e) { stop(); setStatus(`The replay stopped: ${e.message}`, true); }
  }
  draw();
}
function draw() {
  const s = replay.steps[Math.max(0, replayer.position())];
  $('rp-slider').value = String(Math.round((clock - first) / 1000));
  $('rp-time').textContent = whenText(clock);
  $('rp-time').title = `${iso(clock)} (UTC)`;
  const who = s.origin ? `${s.origin}: ` : '';
  $('rp-step').textContent = `Step ${s.n} of ${replay.steps.length - 1}. ${who}${s.what}${s.at ? ' at ' + whenText(Date.parse(s.at)) : ''}`;
  $('rp-step').title = `${s.n}. ${who}${s.what}${s.at ? ' at ' + s.at : ''}`;
  $('rp-back').disabled = clock <= first;
  $('rp-fwd').disabled = clock >= last;
}
function context() {
  const c = replayer.context(queries);
  c.now = iso(clock);
  return c;
}

// ---- Play ----
function advance(wallMs) {   // moves the clock by wallMs of watching; real time in a window, FAST outside
  let left = wallMs, t = clock, guard = 0;
  while (left > 0 && t < last && guard++ < 50) {
    const w = windows.find((x) => t >= x[0] && t < x[1]);
    if (w) {
      const use = Math.min(left, w[1] - t);
      t += use; left -= use;
    } else {
      const next = windows.filter((x) => x[0] > t).map((x) => x[0]).sort((a, b) => a - b)[0];
      const room = (next === undefined ? last : next) - t;
      const use = Math.min(left * FAST, room);
      t += use; left -= use / FAST;
    }
  }
  return Math.min(t, last);
}
function setPlaying(on) {
  playing = on;
  $('rp-play').querySelector('span').textContent = on ? 'Pause' : 'Play';
  $('rp-play').setAttribute('aria-label', on ? 'Pause' : 'Play');
  $('rp-play').firstElementChild.innerHTML = on ? '<path d="M4.5 3h2v8h-2zM8 3h2v8H8z"/>' : '<path d="M4.5 3v8l6-4z"/>';
  clearInterval(timer);
  if (on) {
    lastWall = performance.now();
    timer = setInterval(() => {
      const now = performance.now();
      const wall = now - lastWall;
      lastWall = now;
      setClock(advance(wall));
      if (clock >= last) setPlaying(false);
    }, TICK_MS);
  }
}
function stop() { if (playing) setPlaying(false); }
function togglePlay() {
  if (playing) { setPlaying(false); return; }
  if (clock >= last) setClock(first);
  setPlaying(true);
}
function stepTo(dir) {
  stop();
  if (dir < 0) {
    const t = times.filter((x) => x < clock).pop();
    setClock(t === undefined ? first : t);
  } else {
    const t = times.find((x) => x > clock);
    setClock(t === undefined ? last : t);
  }
}

// ---- the control bar ----
function buildTicks() {
  const span = Math.max(1, last - first);
  const sign = new Set(windows.map((w) => w[0] + BEFORE_MS));
  $('rp-ticks').innerHTML = times.map((t) =>
    `<i class="rp-tick${sign.has(t) ? ' sign' : ''}" style="left:${((t - first) / span * 100).toFixed(3)}%"></i>`).join('');
}
function buildSwitch(index, name) {
  $('rp-switch').innerHTML = index.sessions.map((s) =>
    `<a href="?session=${encodeURIComponent(s.name)}"${s.name === name ? ' class="on" aria-current="true"' : ''}>${esc(s.name)}</a>`).join('');
}
function esc(t) {
  return String(t == null ? '' : t).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// ---- the query drawer ----
async function readDocQueries() {
  const text = await (await fetch(DOCS_PAGE)).text();
  const out = [];
  let label = 'What the version drops';   // the first query has no bold line before it
  for (const line of text.split('\n')) {
    const bold = [...line.matchAll(/\*\*([^*]+?):\*\*/g)];
    if (bold.length) label = bold[bold.length - 1][1];
    if (line.startsWith('.tools/relate ')) {
      const m = /--mode table "(.*)"\s*$/.exec(line);   // the query is the last quoted part of the command
      if (m) out.push({ label: label.replace(/^\w/, (c) => c.toUpperCase()), text: m[1] });
    }
  }
  if (!out.length) throw new Error('no queries found');
  return out;
}
function findVersion() {
  for (const q of [NEWEST_REPLACING, NEWEST_ANY]) {
    const r = replayer.run(q);
    if (!r.error && r.rows.length) return r.rows[0].id;
  }
  return null;
}
function drawQueryList() {
  $('rp-d-id').innerHTML = versionId
    ? `Queries use the newest signed version that replaces another: <b>${esc(versionId)}</b>.`
    : 'This session has no signed version yet, so the queries run as the docs write them.';
  $('rp-d-list').innerHTML = docQueries.map((q, i) =>
    `<button class="rp-q" type="button" data-q="${i}"><span class="rp-qn">${i + 1}</span>${esc(q.label)}</button>`).join('');
}
function queryText(i) {
  const t = docQueries[i].text;
  return versionId ? t.split(DOCS_VERSION).join(versionId) : t;
}
function cell(v) {
  if (v === null || v === undefined) return '<span class="t3">null</span>';
  return esc(typeof v === 'string' ? v : JSON.stringify(v));
}
function showResult(text, out) {
  const el = $('rp-d-out');
  if (out.error) {
    el.innerHTML = `<div class="rp-d-err">${esc(out.error)}</div>`;
    return;
  }
  if (!out.columns.length) {
    const st = Object.entries(out.stats || {}).filter(([, v]) => v).map(([k, v]) => `${k}: ${v}`).join(', ');
    el.innerHTML = `<div class="note">Done${st ? ' (' + esc(st) + ')' : ''}. It returned no rows.</div>`;
    return;
  }
  const rows = out.rows.slice(0, ROW_CAP);
  el.innerHTML = `<table><thead><tr>${out.columns.map((c) => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>` +
    rows.map((r) => `<tr>${out.columns.map((c) => `<td>${cell(r[c])}</td>`).join('')}</tr>`).join('') +
    `</tbody></table><div class="note">${out.rows.length} row${out.rows.length === 1 ? '' : 's'}${out.rows.length > ROW_CAP ? `, the first ${ROW_CAP} shown` : ''}.</div>`;
}
function runText(text) {
  if (!text.trim()) return;
  showResult(text, replayer.run(text));
}
function openDrawer(on) {
  $('rp-drawer').hidden = !on;
  $('rp-queries-btn').setAttribute('aria-expanded', String(on));
  document.body.classList.toggle('rp-drawer-open', on);
}
function reset() {   // the database again from step 0 to the clock's step; whatever a judge wrote is gone
  stop();
  const n = stepNumber();
  replayer = openReplay(relate, replay);
  try { replayer.seek(n); } catch (e) { setStatus(`The replay stopped: ${e.message}`, true); }
  $('rp-d-out').innerHTML = `<div class="note">Reset: the database was replayed from step 0 to step ${n}.</div>`;
  draw();
}
function wire() {
  $('rp-play').addEventListener('click', togglePlay);
  $('rp-back').addEventListener('click', () => stepTo(-1));
  $('rp-fwd').addEventListener('click', () => stepTo(1));
  $('rp-slider').addEventListener('input', (e) => { stop(); setClock(first + Number(e.target.value) * 1000); });
  $('rp-queries-btn').addEventListener('click', () => openDrawer($('rp-drawer').hidden));
  $('rp-d-close').addEventListener('click', () => openDrawer(false));
  $('rp-d-list').addEventListener('click', (e) => {
    const b = e.target.closest('[data-q]');
    if (!b) return;
    const text = queryText(Number(b.dataset.q));
    $('rp-d-box').value = text;
    runText(text);
  });
  $('rp-d-run').addEventListener('click', () => runText($('rp-d-box').value));
  $('rp-d-box').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); runText($('rp-d-box').value); }
  });
  $('rp-d-reset').addEventListener('click', reset);
}

// ---- start ----
async function main() {
  wire();
  let index;
  try {
    index = await getJson('sessions/index.json', 'The list of saved sessions');
    queries = await getJson('queries.json', 'The queries file');
  } catch (e) { fail(e.message); return; }
  const wanted = new URLSearchParams(location.search).get('session') || index.default;
  const entry = index.sessions.find((s) => s.name === wanted);
  buildSwitch(index, entry ? entry.name : null);
  if (!entry) {
    fail(`There is no saved session called "${wanted}". The saved sessions are: ${index.sessions.map((s) => s.name).join(', ')}.`);
    return;
  }
  $('rp-title').textContent = entry.title || entry.name;
  $('rp-note').textContent = entry.note || '';
  $('rp-note').title = entry.note || '';
  try {
    replay = await getJson(`sessions/${encodeURIComponent(entry.name)}/replay.json`, 'The saved session');
  } catch (e) { fail(e.message); return; }
  try {
    relate = await loadRelateBrowser();
  } catch (e) { fail(`Relate's WebAssembly build did not load (${e.message || e}). ${LOCAL_RUN}`); return; }
  try {
    replayer = openReplay(relate, replay);
    replayer.seek(replay.steps.length - 1);
  } catch (e) { fail(`The saved session did not replay: ${e.message}. ${LOCAL_RUN}`); return; }

  first = Date.parse(replay.first_at);
  last = Date.parse(replay.last_at);
  times = [...new Set(replay.steps.filter((s) => s.at).map((s) => Date.parse(s.at)))].sort((a, b) => a - b);
  windows = replay.steps.filter((s) => s.at && s.entry && s.entry.record && s.entry.record.action &&
    s.entry.record.action.action === 'change_of_mind').map((s) => [Date.parse(s.at) - BEFORE_MS, Date.parse(s.at) + AFTER_MS]);
  versionId = findVersion();
  try { docQueries = await readDocQueries(); } catch (e) { docQueries = []; setStatus(`The queries did not load from ${DOCS_PAGE} (${e.message}).`, true); }
  drawQueryList();
  $('rp-slider').max = String(Math.round((last - first) / 1000));
  buildTicks();
  clock = last;
  draw();
  window.RelateShim.ready(context);
  document.body.dataset.rpState = 'ready';
  if (!docQueries.length) return;
  setStatus('Relate is running in this page: the saved session’s signed records were replayed into it. Drag the slider or press Play.');
}
main();
